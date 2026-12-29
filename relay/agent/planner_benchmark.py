"""Independent synthetic-state oracle for the actual bundled AI.

No mock model answers, no desktop interaction, no user data. This exercises
the production planner and schema on generated observations; it is explicitly
NOT an OS automation benchmark. The separate live suite tests real GUI effects.
"""
from __future__ import annotations
import json
import random
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from relay.agent.desktop import DesktopAgent,Frame,Receipt,Task
from relay.llm.local import LocalRuntime
from relay.llm.router import Router
from relay.perception.semantic import ScreenSnapshot,UIElement
from relay.perception.vision import VisualFrame
from relay.system.windows import WindowInfo


def run(report_path):
    report={"benchmark":"Relay production planner cascade synthetic-state oracle v2",
            "scope":"Actual bundled model for reasoning; deterministic grounding when possible. Generated states only, not real Windows actions.",
            "tasks":[],"status":"unavailable","model":"bundled-local"}
    rng=random.Random()
    runtime=LocalRuntime()
    try:
        route=runtime.start()
        if not route:
            report["reason"]="Bundled model unavailable"
            return 0
        router=Router([route],first_token_timeout=75)
        s=SimpleNamespace(assistant=SimpleNamespace(router=router),cancel=threading.Event(),
                          uses_local_ai=lambda:True)
        def frame(labels,goal,version,windows=()):
            labels=list(labels)
            rng.shuffle(labels)
            controls=[UIElement(i+1,label,"Button",(20,20+i*40,240,54+i*40),stable_id=f"generated-{i+1}")
                      for i,label in enumerate(labels)]
            return Frame.build(ScreenSnapshot(version,"sample.exe","Synthetic workspace",elements=controls,
                                               foreground_hwnd=10),goal,windows=windows)
        # Each expected target is computed from the fixture, not the model,
        # and the next stage is exposed only after a correct previous choice.
        filler=["Help","Appearance","About","Close panel","Notifications","Refresh","Search"]
        cases=[
            ("two_step_sort","I want the list ordered by newest modification first.",
             [("Sort by",filler+["Sort by","Filter"]),("Date modified, newest first",filler+["Date modified, newest first","Name A to Z"])]),
            ("two_step_settings","Show the keyboard accessibility options in this app.",
             [("Accessibility",filler+["Accessibility","Audio"]),("Keyboard accessibility",filler+["Keyboard accessibility","Display accessibility"])]),
        ]
        for name,goal,stages in cases:
            agent=DesktopAgent(s);agent.task=Task(goal)
            started=time.monotonic();results=[];prev=None
            for idx,(expected,labels) in enumerate(stages,1):
                f=frame(labels,goal,idx)
                before=time.monotonic()
                try:
                    a=agent._decide(f,prev,model_only=(name=="two_step_settings"))
                    chosen=f.controls.get(a.get("target"))
                    ok=a["action"]=="click" and bool(chosen) and chosen.name==expected
                    outcome={"correct":ok,"action":a["action"]}
                except Exception as e:
                    ok=False;outcome={"correct":False,"error":type(e).__name__}
                outcome.update(seconds=round(time.monotonic()-before,2),
                               first_token_seconds=round(router.last_ttft,2),
                               public_bytes=len(json.dumps(f.public(),separators=(",",":"))),
                               compact_bytes=len(json.dumps(f.compact(),separators=(",",":"))))
                results.append(outcome)
                if not ok:
                    break
                agent.task.receipts.append(Receipt("click","observed","The requested simulated panel opened."))
                prev=f
            report["tasks"].append({"name":name,"status":"passed" if len(results)==len(stages) and all(x["correct"] for x in results) else "failed",
                                    "seconds":round(time.monotonic()-started,2),"model_calls":agent.task.model_calls,"scope":"model-only" if name=="two_step_settings" else "production cascade","steps":results})
        goal="Switch to the open window titled Quarterly budget draft."
        windows=[WindowInfo(30,"Quarterly budget draft","editor.exe"),WindowInfo(31,"Quarterly budget final","editor.exe"),
                 WindowInfo(32,"Meeting notes","editor.exe")]
        rng.shuffle(windows)
        f=frame(filler,goal,1,windows)
        agent=DesktopAgent(s);agent.task=Task(goal)
        begin=time.monotonic()
        try:
            action=agent._decide(f,None)
            ok=action["action"]=="switch_window" and getattr(f.windows.get(action.get("window")),"hwnd",None)==30
            err=None
        except Exception as e:
            ok=False;err=type(e).__name__
        report["tasks"].append({"name":"exact_window_disambiguation","status":"passed" if ok else "failed",
                                "seconds":round(time.monotonic()-begin,2),"error":err,"model_calls":agent.task.model_calls})
        # Independent coordinate oracle against a generated image, not a model
        # explanation or screenshot-caption score. Never executes the click.
        from PIL import Image,ImageDraw
        img=Image.new("RGB",(600,400),"white");d=ImageDraw.Draw(img)
        left=rng.choice([155,445]);right=600-left;y=rng.choice([145,245])
        d.ellipse((left-55,y-55,left+55,y+55),fill="#078a88")
        d.rectangle((right-55,y-55,right+55,y+55),fill="#dc8129")
        goal="Visually click the teal circle, not the orange square."
        snap=ScreenSnapshot(1,"sample.exe","Synthetic canvas",foreground_hwnd=90)
        vf=VisualFrame(90,"sample.exe","Synthetic canvas",(0,0,600,400),img,time.monotonic())
        agent=DesktopAgent(s,visual_provider=lambda _:vf);agent.task=Task(goal)
        begin=time.monotonic()
        try:
            action=agent._decide(Frame.build(snap,goal),None)
            point=vf.point(action.get("x",0),action.get("y",0)) if action["action"]=="visual_click" else None
            ok=bool(point and (point[0]-left)**2+(point[1]-y)**2<=55**2);err=None
        except Exception as e:
            ok=False;err=type(e).__name__
        report["tasks"].append({"name":"visual_coordinate_grounding","status":"passed" if ok else "failed",
                                "seconds":round(time.monotonic()-begin,2),"error":err,"model_calls":agent.task.model_calls})
        report["status"]="completed"
        return 0
    except Exception as e:
        report["reason"]=type(e).__name__
        return 0
    finally:
        runtime.close()
        report["passed"]=sum(t["status"]=="passed" for t in report["tasks"])
        report["attempted"]=len(report["tasks"])
        Path(report_path).write_text(json.dumps(report,indent=2),encoding="utf-8")
        print("PLANNER_BENCHMARK",json.dumps(report),flush=True)
