"""Independent native macOS GUI benchmark on a disposable GitHub runner only.

Widget state is measured from a separate AppKit fixture's disk oracle, never
from the agent's own completion assertion. Actual screen, AX, and Quartz APIs.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import threading

def run(report_path):
    if sys.platform!="darwin" or os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1":
        raise RuntimeError("Native benchmark requires an explicitly disposable macOS desktop")
    from relay.macos import native
    from relay.macos.session import MacSession,MacTTS
    from relay.audio.speech import SpeechQueue
    from relay.agent.desktop import DesktopAgent
    report={"platform":"macos","scope":"Independent AppKit applications and their actual widget-state oracle; actual macOS AX/Quartz, no physical audio output or human-user study.","tasks":[]}
    events=[];processes=[];overlap=[];active=0;lock=threading.Lock()
    def event(name,category,text,t,extra):
        events.append((name,category,text,t,extra))
    def player(audio,sr,stop):
        nonlocal active
        with lock:
            active+=1
            if active>1:overlap.append(True)
        try:stop.wait(max(3.0,min(6.0,len(audio)/sr)))
        finally:
            with lock:active-=1
    if not all(native.permissions()):
        report.update(status="unavailable",reason="Native Accessibility and Screen Recording permissions unavailable")
        Path(report_path).write_text(json.dumps(report,indent=2));return 2
    speech=SpeechQueue(MacTTS(),player=player,event_sink=event)
    session=MacSession(speech=speech);session.accessibility_mode=False
    agent=session.desktop_agent
    def wait_for(pred,seconds=12):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try:
                if pred():return True
            except (OSError,ValueError):pass
            # The disposable command-line fixture runner must process Cocoa
            # workspace notifications between launches. In the installed app
            # the menu-bar event loop is already running.
            from Foundation import NSRunLoop, NSDate
            NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.1))
        return False
    def fresh():
        return session.worker.observe_fresh()
    def run_case(name,fn):
        start=time.monotonic();before=len(report["tasks"])
        try:
            passed,detail=fn()
            report["tasks"].append({"name":name,"status":"passed" if passed else "failed","detail":detail,"seconds":round(time.monotonic()-start,2)})
        except Exception as e:
            unavailable=isinstance(e,RuntimeError) and str(e).startswith("Fixture ")
            report["tasks"].append({"name":name,"status":"unavailable" if unavailable else "failed","detail":type(e).__name__+": "+str(e)[:240],"seconds":round(time.monotonic()-start,2)})
        print(json.dumps(report["tasks"][-1]),flush=True)
        session.stop_speaking()
    with tempfile.TemporaryDirectory(prefix="relay-mac-qa-") as temp:
        root=Path(temp)
        def read(mode):
            try:return json.loads((root/(mode+".json")).read_text())
            except Exception:return {}
        def launch(mode,phrase="Observatory lantern shines over a violet meadow."):
            from AppKit import NSRunningApplication
            app=(Path("mac-fixtures")/(mode+".app")).resolve()
            bundle="com.relay.qa."+mode
            subprocess.run(["/usr/bin/open","-n","-a",str(app),"--args",mode,str(root/(mode+".json")),phrase],check=True,timeout=10)
            if not wait_for(lambda:(root/(mode+".json")).exists(),10):
                raise RuntimeError("Fixture did not create oracle")
            def focus():
                w=native.foreground()
                return w and w.title=="Relay QA "+mode.title()
            def activate_fixture():
                apps=[a for a in native._running() if native._bundle(a)==bundle]
                for running in apps:
                    if running not in processes:processes.append(running)
                    running.activateWithOptions_(3)
                wins=[w for w in native.list_windows() if w.title=="Relay QA "+mode.title()]
                if len(wins)==1:native.activate(wins[0].hwnd)
                return focus()
            if not wait_for(activate_fixture,12):
                front=native._front()
                current={"front":native._bundle(front) if front else None,
                         "foreground":str(native.foreground()),
                         "windows":[(w.title,w.app,w.hwnd) for w in native.list_windows()][:12],
                         "fixture_apps":[(str(a.localizedName()),str(a.bundleIdentifier()),int(a.activationPolicy())) for a in native._running() if "Relay QA" in str(a.localizedName())],
                         "cg_windows":[(x.get("kCGWindowOwnerName"),x.get("kCGWindowName"),x.get("kCGWindowLayer")) for x in native._cg()[:12]]}
                print("FIXTURE_FOREGROUND_DIAGNOSTICS",json.dumps(current,default=str),flush=True)
                raise RuntimeError("Fixture foreground unavailable")
            return True
        def cross():
            phrase="Observatory lantern shines over a violet meadow."
            launch("editor");launch("source",phrase)
            # An explicitly supported local editor identity for the test fixture only.
            agent._editor_aliases["com.relay.qa.editor"]=("relay qa editor",)
            # Derive actual local bundle identity as reported by native AX, since
            # direct bundle execution on hosted desktop may use a localized name.
            targets=[w for w in native.list_windows() if w.title=="Relay QA Editor"]
            if len(targets)==1:agent._editor_aliases[targets[0].app.casefold()]=("relay qa editor",)
            agent.start('Copy the sentence beginning with "Observatory lantern" into the open Relay QA Editor')
            passed=wait_for(lambda:read("editor").get("editorText")==phrase,4)
            return passed,{"oracle_exact_text":passed,"agent_state":agent.task.state,"receipts":[(r.action,r.state) for r in agent.task.receipts]}
        def sort():
            launch("sort");agent.start("Sort the records by newest modification first")
            actual=read("sort").get("order")
            return actual==["Birch","Cedar","Amber"],{"oracle_order":actual,"agent_state":agent.task.state}
        def visual():
            launch("visual");agent.start("Click the red circle")
            if session._pending and session._pending.phrase=="confirm visual click":
                # Explicitly consent to the known harmless fixture click.
                session.handle("confirm visual click")
            result=read("visual")
            return result.get("visualHit") is True and not result.get("wrongVisualHit"),{"oracle":result,"agent_state":agent.task.state}
        def settings():
            launch("settings");agent.start("Show the keyboard accessibility options in this app")
            result=read("settings")
            return result.get("keyboardOpened") is True and result.get("accessibilityOpened") is True and agent.task.state=="finished",{"oracle":result,"agent_state":agent.task.state,"model_calls":agent.task.model_calls,"reason":agent.task.reason,"receipts":[(r.action,r.state,r.subject) for r in agent.task.receipts]}
        def recovery():
            launch("recovery");original=agent._decide;injected=False
            def changing(frame,previous):
                nonlocal injected
                action=original(frame,previous)
                target=frame.controls.get(action.get("target"))
                if not injected and target and target.name=="Sort records":
                    injected=True;(root/"recovery.json.replace").touch()
                    def replaced():
                        snap=fresh()
                        return read("recovery").get("replaced") and snap and any(e.name=="Sort by" for e in snap.elements)
                    wait_for(replaced,5)
                return action
            agent._decide=changing
            try:agent.start("Sort the records by newest modification first")
            finally:agent._decide=original
            result=read("recovery");t=agent.task
            passed=injected and result.get("replaced") and not result.get("oldClicked") and result.get("order")==["Birch","Cedar","Amber"] and t.recovery_count>=1 and any(r.state=="stale" for r in t.receipts) and t.state=="finished"
            return passed,{"oracle":result,"agent_state":t.state,"reason":t.reason,"recovery_count":t.recovery_count,"receipts":[(r.action,r.state,r.subject) for r in t.receipts]}
        def reading():
            launch("reading")
            events.clear();session.set_blind(True);session.stop_speaking()
            session._read()
            if not wait_for(lambda:any(e[0]=="play_start" and e[1]=="reader" and "Amber article" in e[2] for e in events),8):return False,{"reason":"Initial speech never started"}
            # Simulated user makes a native button choice outside the agent.
            snap=fresh();targets=[e for e in snap.elements if e.name=="Article B" and e.role=="Button"]
            ref=session.worker.target(targets[0],snap.foreground_hwnd) if len(targets)==1 else None
            switch=time.perf_counter()
            if not ref or not native.ax_act(ref[1],"AXPress"):return False,{"reason":"Fixture tab action unavailable"}
            if not wait_for(lambda:read("reading").get("article")=="B",2):return False,{"reason":"Fixture did not switch"}
            stopped=wait_for(lambda:any(e[0]=="play_end" and e[1]=="reader" and "Amber article" in e[2] and not e[4].get("completed") for e in events),3)
            session._read()
            blue=wait_for(lambda:any(e[0]=="play_start" and e[1]=="reader" and "Blue article" in e[2] for e in events),8)
            stale=any(e[0]=="play_start" and e[1]=="reader" and "amber" in e[2].casefold() and e[3]>switch+.8 for e in events)
            ended=[e[3]-switch for e in events if e[0]=="play_end" and e[1]=="reader" and "Amber article" in e[2] and not e[4].get("completed")]
            session.set_blind(False)
            return stopped and blue and not stale and not overlap,{"old_stopped":stopped,"new_started":blue,"stale_after_switch":stale,"overlap":bool(overlap),"stop_latency_seconds":round(ended[0],3) if ended else None}
        def voice_toggle():
            from relay.audio import WhisperSTT
            from relay.agent.accessibility_benchmark import pcm16
            from relay.loop import Dispatcher, VoiceLoop
            from relay.core import EventBus
            # Use the production dispatcher and recognizer with synthesized human-language
            # commands; the reader must be active against a real AppKit article.
            launch("reading");events.clear()
            session.set_blind(True);session.stop_speaking()
            session._read()
            if not wait_for(lambda:any(e[0]=="play_start" and e[1]=="reader" for e in events),8):
                return False,{"reason":"Initial article did not speak"}
            bus=EventBus();heard=[];bus.subscribe("voice.heard",lambda e:heard.append(e.data.get("text","")))
            dispatcher=Dispatcher(session);tts=MacTTS()
            voice=VoiceLoop(dispatcher.submit,stt=WhisperSTT(),speech=speech,bus=bus,threaded=False,interrupt=session.stop_speaking);voice.headphones=True
            def command(text):
                audio,sr=tts.synth_to_array(text)
                voice.on_utterance(pcm16(audio,sr),True)
            try:
                # Restart reading after initializing the decoder to ensure active speech.
                session.stop_speaking();events.clear();session._read()
                if not wait_for(lambda:any(e[0]=="play_start" and e[1]=="reader" for e in events),8):
                    return False,{"reason":"Fresh article did not speak"}
                command("Blind mode off")
                off=wait_for(lambda:not session.accessibility_mode and session._watch is None and not dispatcher.busy,10)
                at=time.perf_counter()
                speech.wait_idle(4)
                stale=sum(e[0]=="play_start" and e[1]=="reader" and e[3]>at+.25 for e in events)
                command("Blind mode on")
                on=wait_for(lambda:session.accessibility_mode and not dispatcher.busy,10)
                session.stop_speaking();at=time.perf_counter()
                command("Read the page")
                resumed=wait_for(lambda:any(e[0]=="play_start" and e[1]=="reader" and e[3]>=at and "Amber article" in e[2] for e in events),10)
                return off and on and resumed and not stale and not overlap,{"off_cleared_reader":off,"enabled_again":on,"current_content_resumed":resumed,"stale_chunks":stale,"overlap":bool(overlap),"recognized_commands":heard}
            finally:
                dispatcher.stop();session.stop_speaking()
        try:
            for name,fn in [("cross_application",cross),("sort",sort),("visual",visual),("adaptive_two_step",settings),("native_stale_target_recovery",recovery),("current_document_reading",reading),("voice_blind_mode_toggle",voice_toggle)]:
                run_case(name,fn)
        finally:
            session.close()
            for p in processes:
                try:p.terminate()
                except Exception:pass
    report["passed"]=sum(t["status"]=="passed" for t in report["tasks"])
    report["attempted"]=sum(t["status"] in ("passed","failed") for t in report["tasks"])
    report["unavailable"]=sum(t["status"]=="unavailable" for t in report["tasks"])
    report["status"]="passed" if report["passed"]==len(report["tasks"]) else "unavailable" if report["attempted"]==0 else "failed"
    Path(report_path).write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
    return 0 if report["status"]=="passed" else 1

if __name__=="__main__":raise SystemExit(run(sys.argv[1]))
