"""Native Mac actions, with the shared permission engine and a fresh AX target."""
from __future__ import annotations
import time
from relay.executor.executor import ActionOutcome
from relay.memory.journal import ExecState
from relay.safety import Action
from relay.macos import native as n

KEY={
 "tab":48,"enter":36,"return":36,"esc":53,"left":123,"right":124,"down":125,"up":126,
 "pageup":116,"pagedown":121,"home":115,"end":119,"space":49,"a":0,"c":8,"v":9,
 "f":3,"l":37,"t":17,"n":45,"s":1,"w":13,"o":31,"delete":51,"backspace":51,
}
MOD={
 "ctrl":"kCGEventFlagMaskCommand", # shared Windows agent's conventional shortcuts
 "cmd":"kCGEventFlagMaskCommand","shift":"kCGEventFlagMaskShift","alt":"kCGEventFlagMaskAlternate",
 "control":"kCGEventFlagMaskControl",
}

class MacExecutor:
    def __init__(self,worker,engine,cancel,emergency):
        self.worker=worker;self.engine=engine;self.cancel=cancel;self.emergency=emergency;self.seq=0
    def _run(self,action,fn):
        self.seq+=1;aid=f"mac.{self.seq}"
        dec=self.engine.classify(action)
        if not dec.allowed or dec.requires_confirmation or self.cancel.is_set() or self.emergency.is_engaged:
            return ActionOutcome(aid,ExecState.CANCELLED,"Action not permitted or stopped")
        try:
            ok,detail=fn()
            result=ActionOutcome(aid,ExecState.EXECUTED if ok else ExecState.FAILED,detail)
            # The planner may re-observe only when no input is known to have
            # been sent. Partial insertion or failed AX mutation is uncertain.
            result.no_input=not ok and detail in ("Target changed","Editor changed","Editor is not focused",
                "Editor changed before input","Not an editable control","No native press action",
                "No current toggle state","Unsupported shortcut","Window changed","Visual target changed")
            return result
        except Exception:
            return ActionOutcome(aid,ExecState.FAILED,"Native action could not be verified")
    def _target(self,el,hwnd,cancel):
        if cancel.is_set() or self.cancel.is_set():return None
        target=self.worker.target(el,hwnd)
        if not target:return None
        current=n.foreground()
        if not current or current.hwnd!=hwnd or current.title!=el.window_title or self.cancel.is_set():return None
        return target
    def agent_invoke(self,el,cancel,focus_only=False,expected_hwnd=0):
        def do():
            pair=self._target(el,expected_hwnd,cancel)
            if not pair:return False,"Target changed"
            fresh,ref=pair
            if focus_only:return n.ax_set(ref,"AXFocused",True),"Native AX focus"
            actions=n.ax_actions(ref)
            if "AXPress" in actions:return n.ax_act(ref,"AXPress"),"Native AX press"
            if fresh.role in ("ListItem","TabItem","TreeItem"):
                # Native row selection is safe only for an identified current row.
                try:
                    err,settable=n.q().AXUIElementIsAttributeSettable(ref,"AXSelected",None)
                    if err==0 and settable:return n.ax_set(ref,"AXSelected",True),"Native AX selection"
                except Exception:pass
            return False,"No native press action"
        return self._run(Action("focus" if focus_only else "invoke",target_app=el.app,target_label=el.name,target_role=el.role),do)
    def agent_set_toggle(self,el,cancel,desired,expected_hwnd=0):
        def do():
            pair=self._target(el,expected_hwnd,cancel)
            if not pair:return False,"Target changed"
            fresh,ref=pair
            state=fresh.states.get("toggled")
            if type(state) is not bool:return False,"No current toggle state"
            if state==desired:return True,"Already in requested state"
            return n.ax_act(ref,"AXPress"),"Native toggle; result checked separately"
        return self._run(Action("invoke",target_app=el.app,target_label=el.name,target_role=el.role),do)
    def agent_insert_capture(self,el,text,cancel,expected_hwnd):
        def do():
            pair=self._target(el,expected_hwnd,cancel)
            if not pair:return False,"Editor changed"
            fresh,ref=pair
            if fresh.role not in n.EDITABLE or fresh.states.get("readonly"):return False,"Not an editable control"
            snap=self.worker.live
            if not snap or not snap.focus or (snap.focus.stable_id,snap.focus.bbox)!=(fresh.stable_id,fresh.bbox):return False,"Editor is not focused"
            current=n.foreground()
            if not current or current.hwnd!=expected_hwnd or cancel.is_set():return False,"Editor changed before input"
            old=n.ax_get(ref,"AXValue",None)
            # Never overwrite a populated editor. AX insertion is atomic only
            # for an independently confirmed blank native field.
            if old=="" and fresh.role=="Edit":
                if n.ax_set(ref,"AXValue",text):return True,"Native empty-field insertion"
                return False,"Native insertion uncertain; no retry"
            Q=n.q()
            # Quartz Unicode keyboard events avoid global clipboard races.
            # Restrict to the focused target verified above.
            for i in range(0,len(text),32):
                now=n.foreground()
                if not now or now.hwnd!=expected_hwnd or cancel.is_set():return False,"Stopped during insertion"
                chunk=text[i:i+32]
                down=Q.CGEventCreateKeyboardEvent(None,0,True)
                up=Q.CGEventCreateKeyboardEvent(None,0,False)
                units=len(chunk.encode("utf-16-le"))//2
                Q.CGEventKeyboardSetUnicodeString(down,units,chunk)
                Q.CGEventKeyboardSetUnicodeString(up,units,chunk)
                Q.CGEventPost(Q.kCGHIDEventTap,down);Q.CGEventPost(Q.kCGHIDEventTap,up)
            return True,"Focused Unicode insertion"
        return self._run(Action("type",target_app=el.app,target_label=el.name,target_role=el.role,text=text),do)
    def type_text(self,text):
        snap=self.worker.observe_fresh()
        if not snap or not snap.focus:return ActionOutcome("mac.none",ExecState.FAILED,"No focused editor")
        return self.agent_insert_capture(snap.focus,text,self.cancel,snap.foreground_hwnd)
    def window_op(self,hwnd,op,label):
        return self._run(Action("switch_app",target_label=label),lambda:(op=="activate" and n.activate(hwnd),"Native exact window activation"))
    def hotkey(self,*keys):
        def do():
            if not keys or keys[-1] not in KEY or any(k not in MOD for k in keys[:-1]):return False,"Unsupported shortcut"
            snap=self.worker.live;w=n.foreground()
            if not snap or not w or (w.hwnd,w.title,w.app)!=(snap.foreground_hwnd,snap.foreground_title,snap.foreground_app):return False,"Window changed"
            Q=n.q();flags=0
            for k in keys[:-1]:flags|=int(getattr(Q,MOD[k]))
            for down in (True,False):
                event=Q.CGEventCreateKeyboardEvent(None,KEY[keys[-1]],down)
                Q.CGEventSetFlags(event,flags);Q.CGEventPost(Q.kCGHIDEventTap,event)
            return True,"Native navigation key"
        return self._run(Action("key",text="+".join(keys)),do)
    def press(self,key):return self.hotkey(key)
    def agent_visual_click(self,hwnd,point,label,cancel,revalidate):
        def do():
            if cancel.is_set() or not revalidate() or not n.point_owned(hwnd,point):return False,"Visual target changed"
            Q=n.q()
            for typ in (Q.kCGEventLeftMouseDown,Q.kCGEventLeftMouseUp):
                Q.CGEventPost(Q.kCGHIDEventTap,Q.CGEventCreateMouseEvent(None,typ,point,Q.kCGMouseButtonLeft))
            return True,"Confirmed, current foreground visual click"
        return self._run(Action("click",target_label=label,target_role="visual control"),do)
