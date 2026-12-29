"""macOS Accessibility and Quartz adapter. No shell interpreter or background window reading."""
from __future__ import annotations
import hashlib
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from dataclasses import dataclass
from relay.perception.semantic import UIElement,ScreenSnapshot,Dialog
from relay.safety import is_protected_field

ROLE={
 "AXButton":"Button","AXPopUpButton":"ComboBox","AXMenuButton":"SplitButton","AXMenuItem":"MenuItem",
 "AXLink":"Hyperlink","AXCheckBox":"CheckBox","AXRadioButton":"RadioButton","AXTab":"TabItem",
 "AXTextField":"Edit","AXTextArea":"Edit","AXSearchField":"Edit","AXComboBox":"ComboBox",
 "AXWebArea":"Document","AXStaticText":"Text","AXHeading":"Text","AXRow":"ListItem",
 "AXCell":"DataItem","AXOutline":"Tree","AXList":"List","AXImage":"Image","AXSlider":"Slider",
 "AXDescriptionList":"List","AXScrollArea":"Pane","AXToolbar":"ToolBar","AXGroup":"Group",
 "AXWindow":"Window","AXSheet":"Window","AXDialog":"Window","AXMenu":"Menu","AXMenuBar":"MenuBar",
}
CLICKABLE={"Button","Hyperlink","MenuItem","ListItem","TabItem","CheckBox","RadioButton","SplitButton","ComboBox"}
EDITABLE={"Edit","ComboBox","Document"}

@dataclass(frozen=True)
class WindowInfo:
    hwnd:int
    title:str
    app:str
    pid:int
    bounds:tuple
    cg_id:int
    minimized:bool=False

class _Frameworks:
    def __getattr__(self,name):
        import Quartz,ApplicationServices,CoreFoundation
        for module in (ApplicationServices,Quartz,CoreFoundation):
            if hasattr(module,name):return getattr(module,name)
        raise AttributeError(name)
_frameworks=_Frameworks()
def q():
    return _frameworks

def ax_get(obj,name,default=None):
    try:
        err,val=q().AXUIElementCopyAttributeValue(obj,name,None)
        return val if err==0 and val is not None else default
    except Exception:
        return default

def ax_set(obj,name,val):
    try:return q().AXUIElementSetAttributeValue(obj,name,val)==0
    except Exception:return False

def ax_actions(obj):
    try:
        err,val=q().AXUIElementCopyActionNames(obj,None)
        return tuple(val or ()) if err==0 else ()
    except Exception:return ()

def ax_act(obj,name):
    try:return q().AXUIElementPerformAction(obj,name)==0
    except Exception:return False

def xy(value,kind):
    try:
        ok,point=q().AXValueGetValue(value,kind,None)
        if not ok:return (0,0)
        return tuple(point) if isinstance(point,(list,tuple)) else (point.x,point.y) if hasattr(point,"x") else (point.width,point.height)
    except Exception:return (0,0)

def rect(obj):
    Q=q();p=xy(ax_get(obj,"AXPosition"),Q.kAXValueCGPointType);s=xy(ax_get(obj,"AXSize"),Q.kAXValueCGSizeType)
    return tuple(round(x) for x in (p[0],p[1],p[0]+s[0],p[1]+s[1]))

def _app(pid):
    obj=q().AXUIElementCreateApplication(pid)
    try:q().AXUIElementSetMessagingTimeout(obj,.3)
    except Exception:pass
    return obj

def _running():
    # NSWorkspace's runningApplications can be a cached snapshot until the
    # caller's Cocoa run loop processes launch notifications. The agent runs
    # on worker threads, so discover actual on-screen process IDs as well.
    from AppKit import NSWorkspace, NSRunningApplication
    by_pid={int(a.processIdentifier()):a for a in NSWorkspace.sharedWorkspace().runningApplications()}
    for raw in _cg():
        pid=int(raw.get("kCGWindowOwnerPID",0))
        if pid<=0 or pid in by_pid or int(raw.get("kCGWindowLayer",-1))!=0:continue
        try:
            app=NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if app is not None:by_pid[pid]=app
        except Exception:pass
    return list(by_pid.values())

def _front():
    # Query the system-wide Accessibility focused application, not an
    # NSWorkspace notification cache or the visually top-most window. Keyboard
    # focus is the authoritative boundary for any new input.
    from AppKit import NSWorkspace, NSRunningApplication
    try:
        system=q().AXUIElementCreateSystemWide()
        ref=ax_get(system,"AXFocusedApplication")
        if ref is not None:
            err,pid=q().AXUIElementGetPid(ref,None)
            if err==0 and pid>0:
                app=NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app is not None:return app
    except Exception:pass
    return NSWorkspace.sharedWorkspace().frontmostApplication()

def _bundle(app):
    return str(app.bundleIdentifier() or app.localizedName() or "").lower()

def _cg():
    Q=q()
    try:return list(Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly|Q.kCGWindowListExcludeDesktopElements,Q.kCGNullWindowID) or ())
    except Exception:return []

def _bounds(raw):
    b=raw.get("kCGWindowBounds",{})
    return tuple(round(float(b.get(k,0))) for k in ("X","Y","Width","Height"))

def _match_window(app,ref,windows):
    pid=int(app.processIdentifier());bundle=_bundle(app);title=str(ax_get(ref,"AXTitle","") or app.localizedName() or bundle)
    b=rect(ref);w=b[2]-b[0];h=b[3]-b[1]
    candidates=[]
    for raw in windows:
        if int(raw.get("kCGWindowOwnerPID",-1))!=pid or int(raw.get("kCGWindowLayer",-1))!=0:continue
        x,y,cw,ch=_bounds(raw)
        distance=abs(x-b[0])+abs(y-b[1])+abs(cw-w)+abs(ch-h)
        if distance<=12:
            candidates.append((distance,int(raw.get("kCGWindowNumber",0))))
    candidates.sort()
    cg=candidates[0][1] if candidates and (len(candidates)==1 or candidates[0][0]<candidates[1][0]) else 0
    # AX-only identity is still available with no Screen Recording consent.
    # A synthetic identity is never used for visual click/screenshot.
    token=cg or int.from_bytes(hashlib.blake2s(repr((pid,title,b)).encode(),digest_size=6).digest(),"big")
    return WindowInfo(token,title,bundle,pid,b,cg,bool(ax_get(ref,"AXMinimized",False)))

def _frontref():
    f=_front()
    if f is None:return None,None,None
    if int(f.processIdentifier())==os.getpid():return None,None,None
    root=_app(int(f.processIdentifier()))
    ref=ax_get(root,"AXFocusedWindow") or ax_get(root,"AXMainWindow")
    if ref is None:
        # A few native apps expose their only current window but omit the
        # focused/main attributes until keyboard focus reaches a control.
        refs=[x for x in (ax_get(root,"AXWindows",()) or ()) if not ax_get(x,"AXMinimized",False)]
        if len(refs)==1:ref=refs[0]
    if ref is None:return None,root,None
    return _match_window(f,ref,_cg()),root,ref

def foreground():
    return _frontref()[0]

def list_windows():
    result=[];windows=_cg()
    for app in _running():
        try:
            if int(app.processIdentifier())==os.getpid() or int(app.activationPolicy())!=0:continue
            root=_app(int(app.processIdentifier()))
            for ref in list(ax_get(root,"AXWindows",()) or ())[:16]:
                info=_match_window(app,ref,windows)
                if info.title:result.append(info)
        except Exception:continue
        if len(result)>=80:break
    return result

def activate(hwnd):
    raw=_cg()
    for app in _running():
        try:
            if int(app.activationPolicy())!=0:continue
            root=_app(int(app.processIdentifier()))
            pairs=[(_match_window(app,r,raw),r) for r in list(ax_get(root,"AXWindows",()) or ())[:16]]
            hits=[(w,r) for w,r in pairs if w.hwnd==hwnd]
            if len(hits)!=1:continue
            w,r=hits[0]
            if w.minimized:ax_set(r,"AXMinimized",False)
            app.activateWithOptions_(2)
            ax_act(r,"AXRaise")
            ax_set(root,"AXFocusedWindow",r)
            end=time.monotonic()+1.5
            while time.monotonic()<end:
                now=foreground()
                if now and now.hwnd==hwnd and now.app==w.app:return True
                time.sleep(.07)
            return False
        except Exception:continue
    return False

def permissions(prompt=False):
    Q=q()
    try:
        ax=bool(Q.AXIsProcessTrustedWithOptions({Q.kAXTrustedCheckOptionPrompt:True})) if prompt else bool(Q.AXIsProcessTrusted())
    except Exception:ax=False
    try:screen=bool(Q.CGPreflightScreenCaptureAccess())
    except Exception:screen=False
    return ax,screen

def request_screen():
    try:return bool(q().CGRequestScreenCaptureAccess())
    except Exception:return False

def _label(obj,role):
    for attr in ("AXTitle","AXDescription","AXLabel","AXIdentifier"):
        v=ax_get(obj,attr)
        if isinstance(v,str) and v.strip():return v.strip()[:300]
    if role=="Text":
        v=ax_get(obj,"AXValue","")
        if isinstance(v,str):return v.strip()[:300]
    return ""

def _element(obj,window,path,uid,raw_role=None):
    axrole=raw_role or str(ax_get(obj,"AXRole",""))
    role=ROLE.get(axrole,axrole.removeprefix("AX") or "Group")
    # A tab button in an AXTabGroup is often reported as AXRadioButton.
    name=_label(obj,role);sub=str(ax_get(obj,"AXSubrole",""))
    protected=("Secure" in sub or is_protected_field(role,name))
    b=rect(obj)
    if b[2]<=b[0] or b[3]<=b[1]:return None
    off=(b[2]<=window.bounds[0] or b[0]>=window.bounds[2] or b[3]<=window.bounds[1] or b[1]>=window.bounds[3])
    value=ax_get(obj,"AXValue","") if not protected else ""
    if not isinstance(value,(str,int,float)):value=""
    raw_actions=ax_actions(obj)
    acts=[]
    if "AXPress" in raw_actions:acts.append("invoke")
    if role in EDITABLE:acts.append("set_value")
    enabled=ax_get(obj,"AXEnabled",True)
    focused=bool(ax_get(obj,"AXFocused",False))
    selected=bool(ax_get(obj,"AXSelected",False))
    states={"enabled":bool(enabled),"offscreen":off,"focused":focused,"selected":selected}
    if role in ("CheckBox","RadioButton") and value in (0,1,False,True):
        states["toggled"]=bool(value);acts.append("toggle")
    if protected:states["protected"]=True
    if role in EDITABLE:
        try:
            err,yes=q().AXUIElementIsAttributeSettable(obj,"AXValue",None)
            states["readonly"]=not bool(yes) if err==0 else False
        except Exception:pass
    stable=hashlib.sha1(repr((path,axrole,name,b)).encode()).hexdigest()[:18]
    return UIElement(uid,name,role,b,str(value)[:1800],tuple(acts),states,window.title,
                     stable_id=stable,app=window.app,timestamp=time.monotonic())

def _walk(window,root,ref,limit=360,seconds=2.2):
    result=[];stack=[(ref,())];seen=set();start=time.monotonic();n=0
    target=ax_get(root,"AXFocusedUIElement")
    focus=None
    dialogs=[]
    while stack and n<limit and time.monotonic()-start<seconds:
        obj,path=stack.pop();n+=1
        if len(path)>24:continue
        role=str(ax_get(obj,"AXRole",""))
        if role in ("AXSheet","AXDialog"):
            children=list(ax_get(obj,"AXChildren",()) or ());buttons=[]
            for child in children[:50]:
                if ax_get(child,"AXRole","")=="AXButton":
                    label=_label(child,"Button")
                    if label:buttons.append(label)
            dialogs.append(Dialog(str(ax_get(obj,"AXTitle","Dialog") or "Dialog"),tuple(buttons)))
        if role not in ("AXWindow","AXGroup","AXScrollArea","AXToolbar","AXLayoutArea","AXSplitGroup","AXUnknown","AXMenuBar"):
            e=_element(obj,window,path,n,role)
            if e and (e.name or e.value or e.role in EDITABLE):
                if role=="AXHeading":
                    from dataclasses import replace
                    e=replace(e,states={**e.states,"heading":True})
                result.append((e,obj))
                try:
                    if target is not None and bool(q().CFEqual(obj,target)):focus=e
                except Exception:
                    if e.states.get("focused"):focus=e
        if len(path)<24:
            children=ax_get(obj,"AXVisibleChildren")
            if not children:children=ax_get(obj,"AXChildren",())
            for i,child in reversed(list(enumerate(list(children or ())[:120]))):
                stack.append((child,path+(i,)))
    if focus is None and target is not None:
        # Use an independently observed actual focused element only if it is
        # within the current window; never re-use a prior application's focus.
        e=_element(target,window,("focus",),n+1)
        if e and not e.states.get("offscreen"):
            matches=[el for el,_ in result if (el.name,el.role,el.bbox)==(e.name,e.role,e.bbox)]
            if len(matches)==1:focus=matches[0]
            elif not matches:focus=e;result.append((e,target))
    return result,focus,dialogs

def _observe(version):
    window,root,ref=_frontref()
    if not window:return None,[]
    pairs,focus,dialogs=_walk(window,root,ref)
    selection=""
    if focus and not focus.states.get("protected"):
        target=ax_get(root,"AXFocusedUIElement")
        sel=ax_get(target,"AXSelectedText","") if target is not None else ""
        selection=sel[:1500] if isinstance(sel,str) else ""
    current=foreground()
    if not current or (current.hwnd,current.app,current.title)!=(window.hwnd,window.app,window.title):return None,[]
    snap=ScreenSnapshot(version,window.app,window.title,focus,[e for e,_ in pairs],dialogs,selection,
                        uia_available=True,foreground_hwnd=window.hwnd)
    return snap,pairs

class MacWorker:
    def __init__(self):
        self.live=None;self.version=0;self.lock=threading.RLock();self.pairs=[]
    def observe_fresh(self,timeout=3.0):
        with self.lock:
            self.version+=1
            try:
                import objc
                with objc.autorelease_pool():
                    snap,pairs=_observe(self.version)
                if snap:self.live=snap;self.pairs=pairs
                return snap
            except Exception:return None
    observe=observe_fresh
    def run(self,fn,timeout=3):
        with self.lock:
            try:return fn(),True
            except Exception:return None,False
    def target(self,el,expected_hwnd,allow_dialog=False):
        snap=self.observe_fresh()
        if not snap or snap.foreground_hwnd!=expected_hwnd or snap.foreground_title!=el.window_title or (snap.dialogs and not allow_dialog):return None
        matches=[(e,ref) for e,ref in self.pairs if (e.name,e.role,e.bbox,e.stable_id)==(el.name,el.role,el.bbox,el.stable_id)
                 and e.states.get("enabled") and not e.states.get("protected") and not e.states.get("offscreen")]
        return matches[0] if len(matches)==1 else None
    def stop(self):pass

def attention_key():
    """Cheap current-tab identity; content revision is checked independently."""
    w,root,ref=_frontref()
    if not w:return None
    end=time.monotonic()+.22
    tabs=[];stack=[(ref,0)];seen=0
    while stack and seen<65 and time.monotonic()<end:
        obj,depth=stack.pop();seen+=1
        role=str(ax_get(obj,"AXRole",""))
        if role in ("AXWebArea","AXTextArea","AXDocument"):continue
        if role in ("AXTab","AXRadioButton") and ax_get(obj,"AXSelected",False):
            tabs.append(str(ax_get(obj,"AXTitle","") or ax_get(obj,"AXDescription","")))
        if depth<6:
            children=ax_get(obj,"AXVisibleChildren") or ax_get(obj,"AXChildren",()) or ()
            stack.extend((child,depth+1) for child in reversed(list(children)[:25]))
    return (w.hwnd,w.app,w.title,tuple(sorted(tabs)))

def same_attention(a,b):
    """An unknown selected tab is not a different tab; content hash is the fallback."""
    return bool(a and b and a[:3]==b[:3] and (not a[3] or not b[3] or a[3]==b[3]))

def _doc_tree(ref,limit,max_chars=60000):
    values=[];stack=[ref];count=0;seen=set();start=time.monotonic()
    while stack and count<limit and time.monotonic()-start<2.0:
        obj=stack.pop();count+=1
        role=str(ax_get(obj,"AXRole",""))
        if role in ("AXTextArea","AXTextField","AXStaticText","AXHeading","AXLink"):
            label=_label(obj,ROLE.get(role,"Text"))
            if "Secure" not in str(ax_get(obj,"AXSubrole","")) and not is_protected_field(ROLE.get(role,"Text"),label):
                value=ax_get(obj,"AXValue","") or label
                if isinstance(value,str) and value.strip() and value.strip() not in seen:
                    seen.add(value.strip());values.append(value.strip())
        children=ax_get(obj,"AXChildren",()) or ()
        stack.extend(reversed(list(children)[:150]))
        if sum(map(len,values))>=max_chars:break
    return "\n".join(values)[:max_chars]

def document_text(max_chars=60000):
    w,root,ref=_frontref()
    if not w:return "",""
    # Only the active front window, and only a unique WebArea when browsing.
    stack=[ref];web=[];edits=[];n=0
    while stack and n<300:
        obj=stack.pop();n+=1;role=str(ax_get(obj,"AXRole",""))
        if role=="AXWebArea":
            b=rect(obj)
            if b[2]>b[0] and b[3]>b[1]:web.append(obj)
            continue
        if role=="AXTextArea":edits.append(obj)
        stack.extend(reversed(list(ax_get(obj,"AXVisibleChildren") or ax_get(obj,"AXChildren",()) or ())[:100]))
    if len(web)>1:return w.title,""
    if len(web)==1:body=_doc_tree(web[0],1200,max_chars)
    elif len(edits)==1:body=_doc_tree(edits[0],100,max_chars)
    else:body=_doc_tree(ref,350,max_chars)
    after=foreground()
    return (w.title,body) if after and (after.hwnd,after.app,after.title)==(w.hwnd,w.app,w.title) else ("","")

def document_url():
    """Read only the current visible browser's single AX web area URL."""
    w,_,ref=_frontref()
    if not w:return ""
    stack=[ref];urls=[];count=0;end=time.monotonic()+.55
    while stack and count<140 and time.monotonic()<end:
        obj=stack.pop();count+=1
        role=ax_get(obj,"AXRole","")
        if role=="AXWebArea":
            url=ax_get(obj,"AXURL",None)
            if url:
                try:urls.append(str(url.absoluteString()))
                except Exception:urls.append(str(url))
            continue
        stack.extend(reversed(list(ax_get(obj,"AXVisibleChildren") or ax_get(obj,"AXChildren",()) or ())[:50]))
    after=foreground()
    return urls[0] if len(urls)==1 and after and (after.hwnd,after.title,after.app)==(w.hwnd,w.title,w.app) else ""

def point_owned(hwnd,point):
    w=foreground()
    if not w or not w.cg_id or w.hwnd!=hwnd:return False
    x,y=point
    for raw in _cg():
        if int(raw.get("kCGWindowLayer",0))!=0:continue
        bx,by,bw,bh=_bounds(raw)
        if bx<=x<bx+bw and by<=y<by+bh:
            return int(raw.get("kCGWindowNumber",0))==w.cg_id
    return False

def capture_frame(snapshot):
    from relay.perception.vision import VisualFrame
    from PIL import Image,ImageStat
    w=foreground()
    if not w or not w.cg_id or not permissions()[1] or not snapshot or snapshot.dialogs or (w.hwnd,w.app,w.title)!=(snapshot.foreground_hwnd,snapshot.foreground_app,snapshot.foreground_title):return None
    try:
        with tempfile.TemporaryDirectory(prefix="relay-screen-") as tmp:
            p=Path(tmp)/"window.png"
            subprocess.run(["/usr/sbin/screencapture","-x","-o","-l",str(w.cg_id),"-t","png",str(p)],check=True,timeout=4,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with Image.open(p) as f:image=f.convert("RGB")
        image.thumbnail((1280,900),Image.Resampling.LANCZOS)
        after=foreground()
        if not after or (after.hwnd,after.title,after.app)!=(w.hwnd,w.title,w.app) or max(ImageStat.Stat(image).stddev)<1:return None
        return VisualFrame(w.hwnd,w.app,w.title,w.bounds,image,time.monotonic())
    except Exception:return None
