"""Small native macOS menu-bar app. All normal use is voice-first."""
from __future__ import annotations
import argparse
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse
from relay.config import user_data_dir
from relay.macos.session import MacSession,MacTTS
from relay.macos import native
from relay.loop import Dispatcher,VoiceLoop
from relay.audio import WhisperSTT
from relay.llm.client import Route

class Settings:
    def __init__(self):
        self.path=user_data_dir()/"mac-settings.json";self.data={};self.lock=threading.RLock()
        try:self.data=json.loads(self.path.read_text())
        except Exception:pass
    def get(self,key,default=None):
        with self.lock:return self.data.get(key,default)
    def set(self,key,val):
        with self.lock:
            self.data[key]=val
            temp=self.path.with_suffix(".tmp");temp.write_text(json.dumps(self.data),encoding="utf-8")
            temp.chmod(0o600);temp.replace(self.path)
    def route(self):
        from relay.envfile import offline_forced
        if offline_forced() or not self.get("external_consent"):return None
        try:
            import keyring
            key=keyring.get_password("Relay macOS optional AI","provider")
            url=self.get("endpoint","");model=self.get("model","")
            return Route("mac-optional",url,key,model,timeout=60) if key and url and model else None
        except Exception:return None

def _settings(s):
    from AppKit import NSAlert,NSView,NSTextField,NSSecureTextField,NSButton,NSButtonTypeSwitch,NSModalResponseOK
    # Compact modal panel; native label and secure Keychain entry.
    panel=NSAlert.alloc().init()
    panel.setMessageText_("Relay settings")
    panel.setInformativeText_("Built-in AI is free and private. Optional external AI receives limited semantic UI context only after consent; no screenshots or captured text.")
    view=NSView.alloc().initWithFrame_(((0,0),(320,182)))
    fields={}
    for label,y,cls,value in [
        ("API endpoint",145,NSTextField,s.settings.get("endpoint","https://api.openai.com/v1")),
        ("Model",95,NSTextField,s.settings.get("model","")),
        ("API key",45,NSSecureTextField,""),
    ]:
        title=NSTextField.labelWithString_(label);title.setFrame_(((0,y+24),(320,20)));view.addSubview_(title)
        field=cls.alloc().initWithFrame_(((0,y),(320,23)));field.setStringValue_(value);view.addSubview_(field);fields[label]=field
    agree=NSButton.alloc().initWithFrame_(((0,7),(320,25)));agree.setButtonType_(NSButtonTypeSwitch)
    agree.setTitle_("Allow semantic screen context to this provider");agree.setState_(1 if s.settings.get("external_consent") else 0);view.addSubview_(agree)
    panel.setAccessoryView_(view);panel.addButtonWithTitle_("Save");panel.addButtonWithTitle_("Use built-in AI");panel.addButtonWithTitle_("Cancel")
    result=panel.runModal()
    if result==1001:
        s.stop_speaking();s._dialogue.clear();s.settings.set("external_consent",False);s.external_route=None;s.say("Built-in private AI selected.");return
    if result!=NSModalResponseOK and result!=1000:return
    url=str(fields["API endpoint"].stringValue()).strip().rstrip("/")
    model=str(fields["Model"].stringValue()).strip();key=str(fields["API key"].stringValue()).strip()
    p=urlparse(url)
    if not agree.state() or not (p.scheme=="https" and p.hostname and not p.username and not p.password and not p.query and not p.fragment) or not model:
        s.say("Enter a secure HTTPS endpoint and model, and choose consent, or use built-in AI.");return
    try:
        import keyring
        if key:keyring.set_password("Relay macOS optional AI","provider",key)
        if not keyring.get_password("Relay macOS optional AI","provider"):raise ValueError("missing key")
        s.settings.set("endpoint",url);s.settings.set("model",model);s.settings.set("external_consent",True)
        s.stop_speaking();s._dialogue.clear();s.external_route=s.settings.route()
        s.say("Optional provider saved securely in Keychain.")
    except Exception:s.say("The provider key could not be stored securely. Built-in AI remains available.")

def _permission_prompt(s,start_mic):
    from AppKit import NSAlert
    ax,screen=native.permissions(prompt=True)
    if not screen:
        alert=NSAlert.alloc().init();alert.setMessageText_("Allow Relay to see your current window")
        alert.setInformativeText_("macOS requires Accessibility to control apps, Microphone for voice, and Screen Recording for visual-only controls. These are system permissions; Relay never grants them silently.")
        alert.addButtonWithTitle_("Request Screen Recording");alert.addButtonWithTitle_("Later")
        if alert.runModal()==1000:native.request_screen()
    start_mic()
    if not ax:s.say("Please allow Relay in macOS Privacy and Security, Accessibility.")
    else:s.say("Relay is ready. Say Relay, then give me a task. Or press Control Shift Space.")

def selftest(path):
    """Actual packaged local-model and acoustic round trip; no user desktop required."""
    import time
    import numpy as np
    from relay.llm.local import LocalRuntime
    from relay.llm.router import Router
    from relay.agent.desktop import DesktopAgent,Frame,Task
    from relay.perception.semantic import ScreenSnapshot,UIElement
    report={"platform":"macos","tests":{},"limitations":"No physical microphone/speaker, blind-user trial or independent OSWorld benchmark."}
    runtime=LocalRuntime()
    try:
        t=time.monotonic();audio,sr=MacTTS().synth_to_array("Read the page and click the next button.")
        if sr!=16000:
            audio=np.interp(np.linspace(0,len(audio),int(len(audio)*16000/sr),endpoint=False),np.arange(len(audio)),audio).astype(np.float32)
        tr=WhisperSTT().transcribe_command(audio)
        report["tests"]["offline_speech"]={"passed":"read" in tr.lower() and "page" in tr.lower() and "click" in tr.lower(),"decoded":tr,"seconds":round(time.monotonic()-t,3)}
        t=time.monotonic();route=runtime.start()
        if route:
            router=Router([route],first_token_timeout=75)
            goal="Show the keyboard accessibility options in this app."
            fake=type("FixtureSession",(),{"assistant":type("A",(),{"router":router})(),"uses_local_ai":lambda self:True,"cancel":threading.Event()})()
            agent=DesktopAgent(fake);agent.task=Task(goal)
            stage1=Frame.build(ScreenSnapshot(1,"sample.app","Preferences",elements=[
                UIElement(1,"Audio","Button",(10,20,100,60),stable_id="audio"),
                UIElement(2,"Accessibility","Button",(10,80,100,120),stable_id="accessibility"),
                UIElement(3,"About","Button",(10,140,100,180),stable_id="about")],foreground_hwnd=1),goal)
            a=agent._decide(stage1,None,model_only=True)
            from relay.agent.desktop import Receipt
            chosen=stage1.controls.get(a.get("target"))
            first=a.get("action")=="click" and chosen and chosen.name=="Accessibility"
            agent.task.receipts.append(Receipt("click","observed","Accessibility panel opened",subject="Accessibility"))
            stage2=Frame.build(ScreenSnapshot(2,"sample.app","Preferences",elements=[
                UIElement(4,"Display accessibility","Button",(10,20,100,60),stable_id="display"),
                UIElement(5,"Keyboard accessibility","Button",(10,80,100,120),stable_id="keyboard"),
                UIElement(6,"Help","Button",(10,140,100,180),stable_id="help")],foreground_hwnd=1),goal,previous=stage1)
            a2=agent._decide(stage2,stage1,model_only=True);chosen2=stage2.controls.get(a2.get("target"))
            second=a2.get("action")=="click" and chosen2 and chosen2.name=="Keyboard accessibility"
            report["tests"]["actual_model_plan"]={"passed":bool(first and second and agent.task.model_calls==2),"first":bool(first),"second":bool(second),"seconds":round(time.monotonic()-t,3),"scope":"Generated states; model-only (semantic shortcut deliberately disabled); not live desktop actions","model_calls":agent.task.model_calls}
            # Actual model -> natural reply -> native TTS -> local STT smoke
            # test. This is a genuine generated spoken answer, not canned audio.
            t=time.monotonic();answer="";first_token=None
            for token in router.stream([{"role":"system","content":"Answer in one short natural spoken sentence."},{"role":"user","content":"What is three plus four?"}],max_tokens=40,temperature=0.0):
                if first_token is None:first_token=time.monotonic()-t
                answer+=token
            audio,sr=MacTTS().synth_to_array(answer)
            if sr!=16000:
                audio=np.interp(np.linspace(0,len(audio),int(len(audio)*16000/sr),endpoint=False),np.arange(len(audio)),audio).astype(np.float32)
            heard=WhisperSTT().transcribe_command(audio)
            import re
            report["tests"]["actual_spoken_answer"]={"passed":bool(re.search(r"\b(?:seven|7)\b",answer,re.I) and re.search(r"\b(?:seven|7)\b",heard,re.I)),
                "model_reply":answer[:200],"decoded_audio":heard,"first_token_seconds":round(first_token or 0,3),"total_seconds":round(time.monotonic()-t,3)}
        else:report["tests"]["actual_model_plan"]={"passed":False,"reason":"Bundled runtime unavailable"}
        ax,screen=native.permissions()
        snap=native.MacWorker().observe_fresh() if ax else None
        report["tests"]["native_ax_observation"]={"status":"passed" if snap and snap.elements else "skipped","accessibility_permission":ax,"screen_permission":screen,"observable":bool(snap and snap.elements)}
    except Exception as e:report["error"]=type(e).__name__
    finally:
        runtime.close()
        report["passed"]=all(report["tests"].get(k,{}).get("passed") for k in ("offline_speech","actual_model_plan","actual_spoken_answer")) and "error" not in report
        Path(path).write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report),flush=True)
    return 0 if report["passed"] else 1

def main(argv=None):
    if sys.platform!="darwin":return 2
    parser=argparse.ArgumentParser()
    parser.add_argument("--dialogue-benchmark");parser.add_argument("--mac-selftest");parser.add_argument("--mac-menu-smoke");parser.add_argument("--mac-live-benchmark");parser.add_argument("--version",action="store_true")
    args=parser.parse_args(argv)
    if args.version:
        from relay.macos import __version__
        print(__version__);return 0
    if args.dialogue_benchmark:
        from relay.agent.dialogue_benchmark import run
        return run(args.dialogue_benchmark)
    if args.mac_selftest:return selftest(args.mac_selftest)
    if args.mac_live_benchmark:
        from relay.macos.live_benchmark import run
        return run(args.mac_live_benchmark)
    import rumps
    from AppKit import NSEvent,NSEventMaskKeyDown,NSEventMaskKeyUp,NSEventModifierFlagControl,NSEventModifierFlagShift
    from relay.diagnostics import setup_logging
    setup_logging("INFO")
    settings=Settings()
    # Launch the real menu-bar event loop on the disposable QA runner, never the
    # user's screen. Skip voice hardware/permission modal only in this opt-in test.
    if args.mac_menu_smoke:
        if os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1":return 2
        from relay.audio.speech import SpeechQueue
        session=MacSession(settings=settings,speech=SpeechQueue(MacTTS(),player=lambda *_:None))
    else:session=MacSession(settings=settings)
    session.external_route=settings.route()
    from relay.audio.earcons import earcon
    dispatch=Dispatcher(session);voice=VoiceLoop(dispatch.submit,stt=WhisperSTT(),speech=session.speech,bus=session.bus,
          play_earcon=lambda name:session.speech.play(*earcon(name)),
          say=lambda t:session.say(t),interrupt=session.stop_speaking,open_mic=lambda:session.dictation)
    session.voice=voice
    voice.headphones=bool(settings.get("headphones",False))
    title="Relay"
    class Menu(rumps.App):
        def __init__(self):
            super().__init__(title,quit_button=None)
            self.blind=rumps.MenuItem("Blind mode",callback=self.toggle_blind);self.blind.state=int(session.accessibility_mode)
            self.auto_narration=rumps.MenuItem("Automatic screen narration",callback=self.toggle_auto_narration);self.auto_narration.state=int(session.auto_narration)
            self.headphones=rumps.MenuItem("Headphones / voice barge-in",callback=self.toggle_headphones);self.headphones.state=int(voice.headphones)
            self.listen=rumps.MenuItem("Listening",callback=self.toggle_listen);self.listen.state=1
            self.menu=[rumps.MenuItem("Talk now   ⌃⇧Space",callback=lambda _:voice.push_to_talk()),
                       rumps.MenuItem("Start a computer task…",callback=self.task),
                       rumps.MenuItem("Stop speaking",callback=lambda _:session.stop_speaking()),
                       rumps.MenuItem("Stop computer task",callback=lambda _:dispatch.submit("cancel computer task")),
                       self.blind,self.auto_narration,self.headphones,self.listen,None,
                       rumps.MenuItem("⚙ Settings…",callback=lambda _:_settings(session)),
                       rumps.MenuItem("Permissions…",callback=lambda _:_permission_prompt(session,start_mic)),
                       rumps.MenuItem("Quit Relay",callback=self.quit)]
        def toggle_blind(self,sender):
            session.set_blind(not session.accessibility_mode);sender.state=int(session.accessibility_mode)
        def toggle_auto_narration(self,sender):
            session.set_auto_narration(not session.auto_narration);sender.state=int(session.auto_narration)
        def toggle_headphones(self,sender):
            voice.headphones=not voice.headphones;settings.set("headphones",voice.headphones);sender.state=int(voice.headphones)
            session.say("Headphone interruption "+("enabled" if voice.headphones else "disabled"))
        def toggle_listen(self,sender):
            voice.enabled=not voice.enabled;sender.state=int(voice.enabled);session.say("Listening "+("on" if voice.enabled else "off"))
        def task(self,_):
            from AppKit import NSWorkspace
            previous=NSWorkspace.sharedWorkspace().frontmostApplication()
            w=rumps.Window("Tell Relay the outcome you want. It will inspect the current application.","Computer task",ok="Start",cancel="Cancel",dimensions=(320,70))
            answer=w.run()
            if previous:previous.activateWithOptions_(2)
            if answer.clicked and answer.text.strip():
                threading.Timer(.35,lambda:dispatch.submit("computer task "+answer.text)).start()
        def quit(self,_):
            voice.stop();dispatch.stop();session.close();rumps.quit_application()
    def start_mic():
        try:
            if voice._mic is not None:return
            voice.run();session.say("Relay is listening.")
        except Exception:session.say("Microphone access is unavailable. Allow Relay in macOS Privacy and Security, Microphone.")
    app=Menu()
    # Native global keyboard monitor, never captures or records typed text.
    # A talk-key release finalizes the utterance without a silence delay.
    armed=[False]
    def event(e):
        code=int(e.keyCode());flags=int(e.modifierFlags())
        modifiers=NSEventModifierFlagControl|NSEventModifierFlagShift
        if flags&modifiers==modifiers and code==49 and not armed[0] and int(e.type())==10:
            armed[0]=True;voice.push_to_talk()
        elif code==49 and armed[0] and int(e.type())==11:
            armed[0]=False;voice.finish_push_to_talk()
        elif flags&modifiers==modifiers and code==47 and int(e.type())==10:
            session.stop_speaking()
        elif flags&modifiers==modifiers and code==51 and int(e.type())==10:
            session.emergency.engage("hotkey");session.desktop_agent.cancel()
    monitor=NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(NSEventMaskKeyDown|NSEventMaskKeyUp,event)
    @rumps.timer(0.5)
    def sync_menu(timer):
        app.blind.state=int(session.accessibility_mode)
        app.auto_narration.state=int(session.auto_narration)
        app.headphones.state=int(voice.headphones)
        if getattr(session,"_quit_requested",False):app.quit(None)
    @rumps.timer(1)
    def boot(timer):
        timer.stop()
        if args.mac_menu_smoke:
            try:
                old=session.accessibility_mode
                session.set_blind(not old)
                changed=session.accessibility_mode!=old
                session.set_blind(old)
                old_auto=session.auto_narration;session.set_auto_narration(not old_auto);auto_changed=session.auto_narration!=old_auto;session.set_auto_narration(old_auto)
                report={"menu_started":True,"blind_toggle":changed,"auto_narration_toggle":auto_changed,"hotkey_monitor":monitor is not None,
                    "settings_present":any("Settings" in str(k) for k in app.menu.keys()),
                    "limitations":"Actual native event loop; no physical microphone/speaker."}
                report["passed"]=changed and auto_changed and report["settings_present"] and report["hotkey_monitor"]
                Path(args.mac_menu_smoke).write_text(json.dumps(report,indent=2))
            finally:app.quit(None)
            return
        if not settings.get("first_run"):
            settings.set("first_run",True);_permission_prompt(session,start_mic)
        else:start_mic()
        session.warm()
        threading.Thread(target=lambda:voice.stt._ensure(),daemon=True,name="mac-stt-warm").start()
    app.run()
    if monitor:NSEvent.removeMonitor_(monitor)
    if args.mac_menu_smoke:
        try:return 0 if json.loads(Path(args.mac_menu_smoke).read_text())["passed"] else 1
        except Exception:return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
