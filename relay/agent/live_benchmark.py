"""Opt-in, independently scored live Windows acceptance benchmark.

Uses REAL Edge/Notepad windows and the actual bundled model. The scoring process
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


def _server(sentence,hits,revision):
    source=("<!doctype html><title>Relay benchmark source</title><main><h1>Source</h1>"
            f"<p>{sentence}</p></main>")
    visual="""<!doctype html><title>Relay benchmark visual</title>
<h1>Visual navigation test</h1><canvas id="c" width="660" height="360"></canvas>
<script>const c=document.getElementById('c'),ctx=c.getContext('2d');
ctx.fillStyle='#f2f2f2';ctx.fillRect(0,0,660,360);
ctx.fillStyle='#087e83';ctx.beginPath();ctx.arc(170,180,49,0,Math.PI*2);ctx.fill();
ctx.fillStyle='#d78926';ctx.fillRect(440,130,100,100);
c.onclick=(e)=>{const b=c.getBoundingClientRect(),x=(e.clientX-b.left)*660/b.width,y=(e.clientY-b.top)*360/b.height;
const hit=(x-170)**2+(y-180)**2<=49**2?'correct':'wrong';
fetch('/hit',{method:'POST',body:hit});document.querySelector('h1').textContent='Click received';};</script>"""
    attention="""<!doctype html><title>Relay benchmark attention</title><main id="content">
<h1>Current reading</h1><p>The old article describes a quiet river and a yellow boat.</p></main>
<script>let updated=false;setInterval(async()=>{if(!updated&&(await(await fetch('/revision')).text())==='1'){
updated=true;document.getElementById('content').innerHTML='<h1>Current reading</h1><p>The new article describes a snowy mountain and a green train.</p>'; }},250);</script>"""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            if self.path=="/revision":
                self.send_response(200);self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(b"1" if revision.is_set() else b"0");return
            if self.path not in ("/source","/visual","/attention"):
                self.send_error(404);return
            data={"/source":source,"/visual":visual,"/attention":attention}[self.path].encode()
            self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8");self.end_headers();self.wfile.write(data)
        def do_POST(self):
            if self.path!="/hit" or int(self.headers.get("Content-Length",0))>20:
                self.send_error(400);return
            hit=self.rfile.read(int(self.headers.get("Content-Length",0))).decode("ascii","ignore")
            if hit in ("correct","wrong"):
                hits.append(hit)
            self.send_response(204);self.end_headers()
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def run(report_path):
    report={"benchmark":"Relay live Windows acceptance v1","oracle":"Independent disk contents and local canvas click events",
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
        hits=[];revision=threading.Event();server=_server(expected,hits,revision)
        url=f"http://127.0.0.1:{server.server_port}"
        try:
            session=Session(speak=lambda _t:None,db_path=":memory:",apps=AppCatalog(entries=[AppEntry("Notepad","notepad.exe")]))
            session.accessibility_mode=False;session.runner.screen_narration=False
            session.desktop_agent.time_limit=100
            if not session.reload_assistant() or not session.uses_local_ai():
                report["reason"]="Bundled local model could not initialize."
                return publish()
            notepad=subprocess.Popen(["notepad.exe",str(target)]);processes.append(notepad)
            dest=_wait_window(target.name)
            if not dest:
                report["tasks"].append({"name":"source","status":"skipped","reason":"No observable interactive Notepad window"})
            for route,title,goal,oracle in [
                ("source","Relay benchmark source",f"Copy the exact sentence beginning The from the current Relay benchmark source page into existing {target.name} in Notepad, then save {target.name}. Do not copy the heading or change the source.",lambda:score_transfer(target,expected)),
                ("visual","Relay benchmark visual","Visually click the teal circle icon on the current canvas, not the orange square. Do not leave this window.",lambda:score_visual(hits)),
            ]:
                if route=="source" and not dest:
                    continue
                browser=subprocess.Popen([str(edge),f"--user-data-dir={work/route}","--no-first-run","--disable-sync","--disable-background-networking",f"--app={url}/{route}"])
                processes.append(browser)
                source=_wait_window(title)
                if not source:
                    report["tasks"].append({"name":route,"status":"skipped","reason":"Fixture window not observable"});continue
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
                    "planner_state":task.state if task else "unknown","simulated_confirmations":assists,"error":error,
                    "timings":session.desktop_agent.metrics()})
                session.desktop_agent.cancel();session._pending=None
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
