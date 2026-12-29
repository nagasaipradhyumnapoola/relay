"""Opt-in, independently scored live Windows acceptance benchmark.

Uses real Edge/Notepad and a separate native test editor process, plus the
actual bundled model where reasoning is needed. The scoring process
reads a temporary output file and receives a click event from a local web fixture;
neither the planner nor Relay's outcome messages are used as the success oracle.
Only execute on a disposable, interactive Windows desktop. No external network,
personal files, credentials, or messages. Reports skipped cases honestly.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import random
import subprocess
import tempfile
import threading
import time
import uuid


def score_transfer(path, expected):
    try:
        raw=Path(path).read_bytes()
        text=raw.decode("utf-16") if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else raw.decode("utf-8-sig")
        return text.replace("\r\n","\n").strip()==expected.strip()
    except (OSError,UnicodeError):
        return False


def score_transfer_settled(path,expected,timeout=2.0):
    """Independent file oracle: two matching observations, no second action.
    Wait only for the receiving process's event/timer and disk flush. A wrong,
    duplicate, missing or unstable result is still a failure.
    """
    deadline=time.monotonic()+timeout
    matches=0
    while time.monotonic()<deadline:
        matches=matches+1 if score_transfer(path,expected) else 0
        if matches>=2:
            return True
        time.sleep(.1)
    return False


def transfer_evidence(path,expected):
    import hashlib
    try:
        raw=Path(path).read_bytes()
        text=raw.decode("utf-16") if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else raw.decode("utf-8-sig")
        text=text.replace("\r\n","\n").strip()
        return {"observed_chars":len(text),"expected_chars":len(expected.strip()),
                "observed_sha256":hashlib.sha256(text.encode()).hexdigest(),
                "expected_sha256":hashlib.sha256(expected.strip().encode()).hexdigest()}
    except (OSError,UnicodeError):
        return {"observed_chars":None,"expected_chars":len(expected.strip())}


def score_visual(hits):
    return list(hits)==["correct"]


def _find_edge():
    for base in (os.environ.get("ProgramFiles(x86)"),os.environ.get("ProgramFiles")):
        if base:
            path=Path(base)/"Microsoft/Edge/Application/msedge.exe"
            if path.is_file():
                return path
    return None


def _wait_window(fragment,timeout=20):
    from relay.system.windows import list_windows,activate,foreground
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        matches=[w for w in list_windows() if fragment.casefold() in w.title.casefold()]
        if len(matches)==1 and activate(matches[0].hwnd):
            now=foreground()
            if now and now.hwnd==matches[0].hwnd:
                return matches[0]
        time.sleep(.25)
    return None


def _server(sentence,hits,revision,sort_events=None,visual_ready=None,recovery_signal=None,recovery_events=None):
    source=("<!doctype html><title>Relay benchmark source</title><main><h1>Source</h1>"
            f"<p>{sentence}</p></main>")
    # Randomize the real target location so the oracle cannot be passed by
    # fixed screen coordinates or a memorized fixture.
    rng=random.SystemRandom()
    x=rng.choice([170,490]); y=rng.choice([112,236]); other=660-x
    visual="""<!doctype html><title>Relay benchmark visual</title>
<h1>Visual navigation test</h1><canvas id="c" width="660" height="360"></canvas>
<script>const c=document.getElementById('c'),ctx=c.getContext('2d');
ctx.fillStyle='#f2f2f2';ctx.fillRect(0,0,660,360);
ctx.fillStyle='#087e83';ctx.beginPath();ctx.arc(TARGET_X,TARGET_Y,49,0,Math.PI*2);ctx.fill();
ctx.fillStyle='#d78926';ctx.fillRect(OTHER_X-50,TARGET_Y-50,100,100);
c.onclick=(e)=>{const b=c.getBoundingClientRect(),x=(e.clientX-b.left)*660/b.width,y=(e.clientY-b.top)*360/b.height;
const hit=(x-TARGET_X)**2+(y-TARGET_Y)**2<=49**2?'correct':'wrong';
fetch('/hit',{method:'POST',body:hit});document.querySelector('h1').textContent='Click received';};
requestAnimationFrame(()=>requestAnimationFrame(()=>fetch('/ready',{method:'POST',body:'visual'})));</script>""".replace("TARGET_X",str(x)).replace("TARGET_Y",str(y)).replace("OTHER_X",str(other))
    sort_page="""<!doctype html><title>Relay benchmark records</title>
<main><h1>Records</h1><button id="sort">Sort records</button><button>Filter</button>
<button>Help</button><button>Refresh</button><button>Appearance</button><button>About</button>
<section id="panel"></section><p id="order">Current order: alphabetical</p></main>
<script>document.getElementById('sort').onclick=()=>{
 fetch('/sort-event',{method:'POST',body:'menu'});
 document.getElementById('panel').innerHTML='<button id="old">Oldest first</button> <button id="new">Newest first</button>';
 document.getElementById('old').onclick=()=>choose('oldest');
 document.getElementById('new').onclick=()=>choose('newest');
};
function choose(order){fetch('/sort-event',{method:'POST',body:order});document.getElementById('order').textContent='Current order: '+order+' first';document.getElementById('panel').innerHTML='';}
</script>"""
    recovery_page="""<!doctype html><title>Relay benchmark recovery</title>
<main><h1>Records</h1><button id="sort">Sort records</button>
<section id="panel"></section><p id="order">Current order: alphabetical</p></main>
<script>
let replaced=false;
const initial=document.getElementById('sort');
initial.onclick=()=>fetch('/recovery-event',{method:'POST',body:'old_clicked'});
setInterval(async()=>{if(!replaced&&(await(await fetch('/replace')).text())==='1'){
 replaced=true;
 const fresh=initial.cloneNode(false);fresh.textContent='Sort by';
 fresh.onclick=()=>{fetch('/recovery-event',{method:'POST',body:'menu'});
 document.getElementById('panel').innerHTML='<button id="new">Newest first</button>';
 document.getElementById('new').onclick=()=>{fetch('/recovery-event',{method:'POST',body:'newest'});
 document.getElementById('order').textContent='Current order: newest first';document.getElementById('panel').innerHTML='';};};
 initial.replaceWith(fresh);await fetch('/recovery-event',{method:'POST',body:'replaced'});
}},100);
</script>"""
    attention="""<!doctype html><title>Relay benchmark attention</title><main id="content">
<h1>Current reading</h1><p>The old article describes a quiet river and a yellow boat.</p></main>
<script>let updated=false;setInterval(async()=>{if(!updated&&(await(await fetch('/revision')).text())==='1'){
updated=true;document.getElementById('content').innerHTML='<h1>Current reading</h1><p>The new article describes a snowy mountain and a green train.</p>'; }},250);</script>"""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            if self.path=="/replace":
                self.send_response(200);self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(b"1" if recovery_signal and recovery_signal.is_set() else b"0");return
            if self.path=="/revision":
                self.send_response(200);self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(b"1" if revision.is_set() else b"0");return
            if self.path not in ("/source","/visual","/attention","/sort","/recovery"):
                self.send_error(404);return
            data={"/source":source,"/visual":visual,"/attention":attention,"/sort":sort_page,"/recovery":recovery_page}[self.path].encode()
            self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8");self.end_headers();self.wfile.write(data)
        def do_POST(self):
            if self.path not in ("/hit","/sort-event","/ready","/recovery-event") or int(self.headers.get("Content-Length",0))>20:
                self.send_error(400);return
            hit=self.rfile.read(int(self.headers.get("Content-Length",0))).decode("ascii","ignore")
            if self.path=="/ready" and hit=="visual" and visual_ready is not None:
                visual_ready.set()
            elif self.path=="/hit" and hit in ("correct","wrong"):
                hits.append(hit)
            elif self.path=="/recovery-event" and recovery_events is not None and hit in ("replaced","menu","newest","old_clicked"):
                recovery_events.append(hit)
            elif self.path=="/sort-event" and sort_events is not None and hit in ("menu","newest","oldest"):
                sort_events.append(hit)
            self.send_response(204);self.end_headers()
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def run(report_path):
    report={"benchmark":"Relay live Windows acceptance v2","oracle":"Independent disk contents and local canvas click events",
            "model":"bundled-local","tasks":[],"status":"not_run"}
    path=Path(report_path)
    def publish():
        report["passed"]=sum(t["status"]=="passed" for t in report["tasks"])
        report["attempted"]=sum(t["status"] in ("passed","failed") for t in report["tasks"])
        if report["attempted"]==0:
            report["status"]="unavailable"
        path.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print("LIVE_BENCHMARK",json.dumps(report),flush=True)
        return 0
    if os.name!="nt" or os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1":
        report["reason"]="Requires an explicitly enabled disposable interactive Windows runner."
        return publish()
    edge=_find_edge()
    if not edge:
        report["reason"]="Microsoft Edge executable unavailable."
        return publish()
    from relay.session import Session
    from relay.system.apps import AppCatalog, AppEntry
    from relay.system.windows import foreground
    import psutil
    processes=[]; session=None; server=None
    with tempfile.TemporaryDirectory(prefix="relay-bench-",ignore_cleanup_errors=True) as folder:
        work=Path(folder)
        # Different sentence on each run; model sees it only on the source page.
        suffix=uuid.uuid4().hex[:5]
        expected=f"The amber lantern rests beside the cedar shelf, marker {suffix}."
        target=work/"relay-bench-destination.txt";target.write_text("",encoding="utf-8")
        hits=[];sort_events=[];revision=threading.Event();visual_ready=threading.Event();recovery_signal=threading.Event();recovery_events=[];server=_server(expected,hits,revision,sort_events,visual_ready,recovery_signal,recovery_events)
        url=f"http://127.0.0.1:{server.server_port}"
        try:
            session=Session(speak=lambda _t:None,db_path=":memory:",apps=AppCatalog(entries=[AppEntry("Notepad","notepad.exe")]))
            session.accessibility_mode=False;session.runner.screen_narration=False
            session.desktop_agent.time_limit=100
            if not session.reload_assistant() or not session.uses_local_ai():
                report["reason"]="Bundled local model could not initialize."
                return publish()
            # Dedicated fixture is a real distinct Win32 process. The test
            # grants only its exact name to the agent's in-memory editor policy.
            # The production editor allowlist is unchanged.
            editor_path=Path(os.environ.get("RELAY_BENCHMARK_EDITOR",""))
            fixture_dest=work/"native-editor-output.txt"
            fixture=None
            if editor_path.is_file() and editor_path.name.casefold()=="relay-benchmark-editor.exe":
                native=subprocess.Popen([str(editor_path),str(fixture_dest)]);processes.append(native)
                fixture=_wait_window("Relay benchmark editor")
                if fixture and fixture.app.casefold()==editor_path.name.casefold():
                    session.desktop_agent._editor_aliases[fixture.app.casefold()]=("benchmark editor",)
                else:
                    fixture=None
            if not fixture:
                report["tasks"].append({"name":"cross_application","status":"skipped","reason":"No observable independent native editor fixture"})
            try:
                notepad=subprocess.Popen(["notepad.exe",str(target)]);processes.append(notepad)
                dest=_wait_window(target.name)
            except OSError:
                dest=None
            if not dest:
                report["tasks"].append({"name":"source","status":"skipped","reason":"No observable interactive Notepad window"})
            for route,title,goal,oracle in [
                ("cross_application","Relay benchmark source","Copy the exact sentence beginning The from the current page into the open benchmark editor.",lambda:score_transfer_settled(fixture_dest,expected)),
                ("sort","Relay benchmark records","I want these records ordered from most recent to oldest.",lambda:list(sort_events)==["menu","newest"]),
                ("source","Relay benchmark source",f"Copy the exact sentence beginning The from the current Relay benchmark source page into existing {target.name} in Notepad, then save {target.name}. Do not copy the heading or change the source.",lambda:score_transfer_settled(target,expected)),
                ("visual","Relay benchmark visual","Visually click the teal circle icon on the current canvas, not the orange square. Do not leave this window.",lambda:score_visual(hits)),
            ]:
                if (route=="source" and not dest) or (route=="cross_application" and not fixture):
                    continue
                page="source" if route=="cross_application" else route
                browser=subprocess.Popen([str(edge),f"--user-data-dir={work/route}","--no-first-run","--disable-sync","--disable-background-networking",f"--app={url}/{page}"])
                processes.append(browser)
                source=_wait_window(title)
                if not source:
                    report["tasks"].append({"name":route,"status":"skipped","reason":"Fixture window not observable"});continue
                if route=="visual" and not visual_ready.wait(10):
                    report["tasks"].append({"name":route,"status":"failed","reason":"Independent visual fixture never reported rendered canvas"});continue
                if route=="visual":
                    # The browser reports its painted canvas; allow compositor
                    # submission to settle, without giving the agent any target coordinates.
                    time.sleep(.35)
                begin=time.monotonic();assists=0;error=None
                try:
                    session.desktop_agent.start(goal)
                    # Only the explicit, pre-authorized low-risk visual test click
                    # gets a simulated spoken approval. No other confirmations.
                    pending=session._pending
                    now=foreground()
                    if route=="visual" and pending and pending.phrase=="confirm visual click" and now and now.hwnd==source.hwnd:
                        session.handle("confirm visual click");assists=1
                except Exception as exc:
                    error=type(exc).__name__
                task=session.desktop_agent.task
                report["tasks"].append({"name":route,"status":"passed" if oracle() else "failed",
                    "seconds":round(time.monotonic()-begin,2),"attempts":len(task.receipts) if task else 0,
                    "planner_state":task.state if task else "unknown","planner_reason":task.reason if task else "",
                    "receipts":[{"action":r.action,"state":r.state,"detail":r.detail,"subject":r.subject} for r in task.receipts] if task else [],
                    "simulated_confirmations":assists,"error":error,
                    "sort_events":list(sort_events) if route=="sort" else None,
                    "transfer_evidence":transfer_evidence(fixture_dest if route=="cross_application" else target,expected) if route in ("cross_application","source") else None,
                    "timings":session.desktop_agent.metrics()})
                session.desktop_agent.cancel();session._pending=None
                # Close only this isolated fixture profile before another source
                # page with the same title is launched.
                from relay.system.windows import request_close
                try:
                    request_close(source.hwnd)
                except Exception:
                    pass
            # Force a real external UI change after the first grounded action
            # is chosen, before execution. The browser independently records
            # whether the obsolete or fresh native control received input.
            browser=subprocess.Popen([str(edge),f"--user-data-dir={work/'recovery'}","--no-first-run","--disable-sync","--disable-background-networking",f"--app={url}/recovery"])
            processes.append(browser)
            recovery_window=_wait_window("Relay benchmark recovery")
            if recovery_window:
                agent=session.desktop_agent;original=agent._decide;injected=False;begin=time.monotonic()
                def changing(frame,previous):
                    nonlocal injected
                    action=original(frame,previous)
                    target=frame.controls.get(action.get("target"))
                    if not injected and target and target.name=="Sort records":
                        injected=True;recovery_signal.set();deadline=time.monotonic()+5
                        while time.monotonic()<deadline:
                            observed=agent._observe()
                            if "replaced" in recovery_events and observed and any(e.name=="Sort by" for e in observed.elements):break
                            time.sleep(.10)
                    return action
                agent._decide=changing
                try:agent.start("Sort the records by newest modification first")
                finally:agent._decide=original
                deadline=time.monotonic()+2
                while "newest" not in recovery_events and time.monotonic()<deadline:time.sleep(.05)
                t=agent.task
                ok=injected and recovery_events==["replaced","menu","newest"] and t.recovery_count>=1 and any(r.state=="stale" for r in t.receipts) and t.state=="finished"
                report["tasks"].append({"name":"native_stale_target_recovery","status":"passed" if ok else "failed","seconds":round(time.monotonic()-begin,2),"events":recovery_events,"state":t.state,"reason":t.reason,"receipts":[{"action":r.action,"state":r.state,"subject":r.subject} for r in t.receipts],"recovery_count":t.recovery_count})
                from relay.system.windows import request_close
                try:request_close(recovery_window.hwnd)
                except Exception:pass
            else:report["tasks"].append({"name":"native_stale_target_recovery","status":"skipped","reason":"No observable recovery fixture"})
            browser=subprocess.Popen([str(edge),f"--user-data-dir={work/'attention'}","--no-first-run","--disable-sync","--disable-background-networking",f"--app={url}/attention"])
            processes.append(browser)
            window=_wait_window("Relay benchmark attention")
            if window:
                begin=time.monotonic()
                session.handle("read the page")
                loaded=session.reader.has_content
                revision.set()
                deadline=time.monotonic()+12
                while session.reader.has_content and time.monotonic()<deadline:
                    time.sleep(.25)
                # Independent fixture changes content at the same title; verify the
                # old cursor cannot resume rather than accepting a spoken claim.
                passed=loaded and not session.reader.has_content and not session.reader.resume()
                report["tasks"].append({"name":"attention","status":"passed" if passed else "failed","seconds":round(time.monotonic()-begin,2),"initial_read_loaded":bool(loaded)})
            else:
                report["tasks"].append({"name":"attention","status":"skipped","reason":"Fixture window not observable"})
            report["status"]="completed"
            return publish()
        except Exception as exc:
            report["reason"]=type(exc).__name__
            return publish()
        finally:
            if session:
                try: session.close()
                except Exception: pass
            if server:
                try: server.shutdown();server.server_close()
                except Exception: pass
            for p in reversed(processes):
                try:
                    if p.poll() is None:
                        proc=psutil.Process(p.pid)
                        for child in proc.children(recursive=True): child.terminate()
                        proc.terminate()
                except (psutil.Error,OSError): pass
