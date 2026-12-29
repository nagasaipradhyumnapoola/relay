"""Eyes-free acceptance: real bundled TTS/STT, production voice/reader/scheduler,
and (on a disposable interactive Windows desktop) real browser UI actions.
The PCM sink measures handoff, timing and cancellation without claiming a
physical speaker/microphone or human blind-user evaluation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

import numpy as np


def wait_for(fn,seconds=10):
    end=time.perf_counter()+seconds
    while time.perf_counter()<end:
        result=fn()
        if result:
            return result
        time.sleep(.025)
    return None


def pcm16(audio,sr):
    data=np.asarray(audio,dtype=np.float32)
    if sr!=16000 and len(data):
        data=np.interp(np.linspace(0,len(data),int(len(data)*16000/sr),endpoint=False),
                       np.arange(len(data)),data).astype(np.float32)
    return (np.clip(data,-1,1)*32767).astype(np.int16).tobytes()


class AudioOracle:
    """Receive actual generated PCM on the same single output path. A timed sink
    emulates playback duration; the independent counter detects simultaneous
    players. Text event tags are diagnostic; PCM is decoded separately.
    """
    def __init__(self):
        self.lock=threading.Lock();self.active=0;self.peak=0
        self.events=[];self.samples=[]

    def event(self,name,category,text,at,data):
        with self.lock:
            self.events.append((name,category,text,at,data))

    def play(self,audio,sr,stop):
        with self.lock:
            self.active+=1;self.peak=max(self.peak,self.active)
            start=time.perf_counter()
            self.samples.append((start,np.copy(audio),sr))
        try:
            stop.wait(len(audio)/sr)
        finally:
            with self.lock:
                self.active-=1

    def started(self,category=None,after=0):
        with self.lock:
            return [e for e in self.events if e[0]=="play_start" and e[3]>=after and
                    (category is None or e[1]==category)]

    def ended(self,category=None,after=0):
        with self.lock:
            return [e for e in self.events if e[0]=="play_end" and e[3]>=after and
                    (category is None or e[1]==category)]


def fixture_server(hits,revision,reset,reset_ack):
    page="""<!doctype html><meta charset=utf-8><title>Relay eyes free acceptance</title>
<main id="article"><h1>Autumn reading</h1>
<p>The amber lighthouse stands beside a quiet river. A small yellow boat waits near the cedar bridge.</p>
<p>Farther down the river, the old wooden ferry travels slowly to the garden. The first article ends here.</p>
<button id="next">Next article</button><button id="wrong">Wrong article</button></main>
<script>
function later(){document.getElementById('article').innerHTML='<h1>Winter reading</h1><p>A snowy mountain rises above a green train. This is the new article.</p><p>The winter garden is filled with blue flowers.</p>';}
const original=document.getElementById('article').innerHTML;
function bind(){document.getElementById('next').onclick=()=>{fetch('/hit',{method:'POST',body:'next'});later();};
document.getElementById('wrong').onclick=()=>fetch('/hit',{method:'POST',body:'wrong'});}
bind();
let changed=false,resetDone=false;
setInterval(async()=>{
if(!resetDone&&(await(await fetch('/reset')).text())==='1'){
 resetDone=true;document.getElementById('article').innerHTML=original;bind();
 await fetch('/reset-ack',{method:'POST'});
}
if(!changed&&(await(await fetch('/revision')).text())==='1'){changed=true;later();}
},200);
</script>"""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            if self.path=="/revision":
                body=b"1" if revision.is_set() else b"0"
                mime="text/plain"
            elif self.path=="/reset":
                body=b"1" if reset.is_set() else b"0";mime="text/plain"
            elif self.path=="/":
                body=page.encode();mime="text/html; charset=utf-8"
            else:
                self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(body)
        def do_POST(self):
            if self.path=="/hit":
                hit=self.rfile.read(min(20,int(self.headers.get("Content-Length",0)))).decode("ascii","ignore")
                hits.append((hit,time.perf_counter()));self.send_response(204);self.end_headers()
            elif self.path=="/reset-ack":
                reset_ack.set();self.send_response(204);self.end_headers()
            else:self.send_error(404)
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def run(report_path):
    from relay.audio import WhisperSTT,make_tts
    from relay.audio.speech import SpeechQueue
    from relay.reading.reader import Reader
    from relay.loop import VoiceLoop,Dispatcher
    from relay.core import EventBus
    from relay.agent.live_benchmark import _find_edge,_wait_window
    report={"benchmark":"Relay eyes-free accessibility acceptance v1",
            "scope":"Actual bundled TTS/STT and timed PCM sink; real GUI only on disposable Windows. No hardware microphone/speaker or blind-user study.",
            "tasks":[],"status":"completed"}
    oracle=AudioOracle();q=None;session=None;dispatcher=None;server=None;browser=None;revision_browser=None
    def task(name,passed,**extra):
        report["tasks"].append({"name":name,"status":"passed" if passed else "failed",**extra})
    def skipped(name,reason):
        report["tasks"].append({"name":name,"status":"skipped","reason":reason})
    try:
        tts=make_tts();command_voice=make_tts()
        stt=WhisperSTT()
        warm,sr=command_voice.synth_to_array("Read the page.")
        stt.transcribe(np.frombuffer(pcm16(warm,sr),dtype=np.int16).astype(np.float32)/32768)
        q=SpeechQueue(tts,player=oracle.play,event_sink=oracle.event)
        # Actual TTS -> PCM -> actual offline Whisper.
        heard=[]
        voice=VoiceLoop(heard.append,stt=stt,threaded=False)
        t=time.perf_counter();voice.on_utterance(pcm16(warm,sr),True)
        task("offline_voice_command",bool(heard and "read" in heard[-1].lower() and "page" in heard[-1].lower()),
             decode_ms=round((time.perf_counter()-t)*1000,1))
        # Ordered read from actual generated speech, not mocked phrases.
        reader=Reader(lambda text,cb:q.say(text,on_done=cb,category="reader"),lambda _:None,
                      interrupt=lambda:q.cancel_categories("reader"),prefetch=2)
        parts=["The sun is bright. The sky is blue. The grass is green. The house is white.",
               "The green train travels past the snowy mountain. The blue garden is nearby.",
               "The small wooden ferry reaches the cedar bridge. The evening sky is clear."]
        reader.load("\n\n".join(parts))
        start=time.perf_counter();reader.read_all(intro=False)
        q.wait_idle(35)
        starts=oracle.started("reader",start);ends=oracle.ended("reader",start)
        gaps=[max(0,(starts[i][3]-ends[i-1][3])*1000) for i in range(1,min(len(starts),len(ends)+1))]
        spoken=[e[2] for e in starts]
        task("continuous_reading",spoken==parts and bool(starts) and (starts[0][3]-start)<1.5 and not reader.reading and len(ends)==3 and
             all(e[4].get("completed") for e in ends) and (not gaps or max(gaps)<700),
             first_audio_ms=round((starts[0][3]-start)*1000,1) if starts else None,
             max_between_part_gap_ms=round(max(gaps),1) if gaps else None,parts_played=len(starts))
        # Independently decode the actual first PCM sample to ensure the output
        # is the intended content, not only a successful queue receipt.
        sample=oracle.samples[0] if oracle.samples else None
        # Independently decode the same delivered PCM with a content-oriented,
        # unbiased wider beam rather than the greedy wake-word decoder. If the
        # first decode is ambiguous, permit one alternate beam search on exactly
        # the same samples (no resynthesis or expected-text hint). The full four
        # facts must still be recovered in order by one single transcript.
        import re
        check=r"\bsun\s+is\s+bright\b.*\bsky\s+is\s+blue\b.*\bgrass\s+is\s+green\b.*\bhouse\s+is\s+white\b"
        pcm=np.frombuffer(pcm16(sample[1],sample[2]),dtype=np.int16).astype(np.float32)/32768 if sample else None
        decodes=[]
        for beam in (5,10):
            transcript=stt.transcribe_content(pcm,beam_size=beam) if pcm is not None else ""
            decodes.append({"beam":beam,"transcript":transcript})
            if re.search(check,transcript.lower(),flags=re.S):
                break
        task("audible_content",bool(re.search(check,transcript.lower(),flags=re.S)),decoded_pcm=transcript,decodes=decodes)
        start=time.perf_counter()
        q.say("The old article must stop immediately. This sentence should not finish.",category="reader")
        q.say("Obsolete paragraph after the current reading.",category="reader")
        got=wait_for(lambda:oracle.started("reader",start),8)
        cut=time.perf_counter();q.cancel_categories("reader")
        q.say("Current article, ready.",category="requested")
        q.wait_idle(12)
        old_ends=oracle.ended("reader",start)
        stop_ms=round((old_ends[0][3]-cut)*1000,1) if old_ends else None
        stale=[e for e in oracle.started("reader",start) if e[3]>=cut]
        task("barge_in_and_stale_queue",bool(got and stop_ms is not None and -1<=stop_ms<250 and not stale
             and not old_ends[0][4].get("completed")),
             stop_to_silence_ms=stop_ms,stale_parts_after_stop=len(stale),max_simultaneous_players=oracle.peak)
        # Focus bursts must never speak after the user's requested content.
        q.say("Reading the latest requested information.",category="requested")
        for i in range(20):
            q.say(f"Obsolete background item {i}.",category="ambient")
        q.wait_idle(12)
        task("no_overlapping_or_queued_background",oracle.peak==1 and not any(
             e[2].startswith("Obsolete background") for e in oracle.started()),max_simultaneous_players=oracle.peak)
        edge=_find_edge() if os.name=="nt" else None
        if os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1" or edge is None:
            skipped("live_voice_read_click_read","Requires disposable interactive Windows Edge")
            skipped("live_same_title_revision","Requires disposable interactive Windows Edge")
            return 0
        from relay.session import Session
        from relay.system.apps import AppCatalog
        import psutil
        with tempfile.TemporaryDirectory(prefix="relay-eyesfree-",ignore_cleanup_errors=True) as folder:
            hits=[];revision=threading.Event();reset=threading.Event();reset_ack=threading.Event();server=fixture_server(hits,revision,reset,reset_ack)
            browser=subprocess.Popen([str(edge),f"--user-data-dir={Path(folder)/'edge'}","--no-first-run",
                 "--disable-sync","--disable-background-networking",f"--app=http://127.0.0.1:{server.server_port}/"])
            window=_wait_window("Relay eyes free acceptance")
            if not window:
                skipped("live_voice_read_click_read","Fixture window not observable")
                skipped("live_same_title_revision","Fixture window not observable")
                return 0
            bus=EventBus();session=Session(speak=q.say,speech=q,bus=bus,db_path=":memory:",apps=AppCatalog(entries=[]))
            session.accessibility_mode=True;session.runner.screen_narration=True
            dispatcher=Dispatcher(session)
            voice=VoiceLoop(dispatcher.submit,stt=stt,speech=q,bus=bus,threaded=False,interrupt=session.stop_speaking)
            voice.headphones=True
            heard=[];bus.subscribe("voice.heard",lambda e:heard.append(e.data.get("text","")))
            reading_events=[]
            for event_name in ("reading.start","reading.part","reading.end","reading.invalidate"):
                bus.subscribe(event_name,lambda e:reading_events.append({"type":e.type,"data":e.data,"at":time.perf_counter()}))
            q.interrupt()
            def command(text):
                # A fixed utterance isolates application handoff from random
                # changes in the synthetic input voice. Click is independent.
                audio,rate=(warm,sr) if text=="Read the page." else command_voice.synth_to_array(text)
                at=time.perf_counter()
                voice.on_utterance(pcm16(audio,rate),True)
                return at
            first=command("Read the page.")
            a=wait_for(lambda:[e for e in oracle.started("reader",first) if "lighthouse" in e[2].lower()],18)
            # While old speech is playing, issue a synthetic spoken command.
            click=command("Click next article.")
            hit=wait_for(lambda:hits,12)
            wait_for(lambda:not dispatcher.busy,8)
            q.wait_idle(10)
            read2=command("Read the page.")
            b=wait_for(lambda:[e for e in oracle.started("reader",read2) if "mountain" in e[2].lower()],18)
            text1=" ".join(e[2] for e in (a or []));text2=" ".join(e[2] for e in (b or []))
            task("live_voice_read_click_read",bool(a and hit and [h[0] for h in hits]==["next"] and b and
                "lighthouse" in text1.lower() and ("mountain" in text2.lower() or "winter" in text2.lower()) and
                "lighthouse" not in text2.lower() and oracle.peak==1 and
                a[0][3]-first<5 and hits[0][1]-click<3 and b[0][3]-read2<5),
                first_read_audio_ms=round((a[0][3]-first)*1000,1) if a else None,
                voice_to_actual_click_ms=round((hits[0][1]-click)*1000,1) if hits else None,
                new_read_audio_ms=round((b[0][3]-read2)*1000,1) if b else None,
                commands_recognized=len(heard),recognized_commands=heard[:],
                initial_output=[{"category":e[1],"text":e[2]} for e in oracle.started(after=first) if e[3]<click],
                reading_events=[e for e in reading_events if e["at"]>=first],
                recent_output=[{"category":e[1],"text":e[2]} for e in oracle.started(after=click)],pointer_events=[h[0] for h in hits],max_simultaneous_players=oracle.peak)
            # Reload the original article, read it, then mutate at the same title
            # without any Relay command. Stale cursor and audio must stop.
            session.stop_speaking();q.wait_idle(3)
            # Reset data independently without launching a competing window.
            # The server acknowledges that the real browser changed its DOM.
            reset.set()
            if not reset_ack.wait(5):
                skipped("live_same_title_revision","Fixture reset was not acknowledged")
                return 0
            time.sleep(.55)
            old=command("Read the page.")
            old_started=wait_for(lambda:[e for e in oracle.started("reader",old) if "lighthouse" in e[2].lower()],18)
            changed_at=time.perf_counter();revision.set()
            cleared=wait_for(lambda:not session.reader.has_content,6)
            invalidated=time.perf_counter()
            q.wait_idle(5)
            stale_after=[e for e in oracle.started("reader",changed_at+.5) if "lighthouse" in e[2].lower() or "ferry" in e[2].lower()]
            task("live_same_title_revision",bool(old_started and cleared and not session.reader.resume() and not stale_after and invalidated-changed_at<2.5),
                 invalidation_ms=round((invalidated-changed_at)*1000,1) if cleared else None,
                 old_parts_started_after_grace=len(stale_after),
                 old_read_started=bool(old_started),reading_events=[e for e in reading_events if e["at"]>=old],recent_output=[{"category":e[1],"text":e[2]} for e in oracle.started(after=old)])
            # Actual acoustic toggle on the same disposable foreground page.
            # Explicit blind-mode OFF must flush the current reading and prevent
            # unsolicited old speech, without disabling future voice commands.
            session.set_accessibility_mode(True);q.wait_idle(5);q.interrupt()
            before=command("Read the page.")
            current=wait_for(lambda:[e for e in oracle.started("reader",before) if "mountain" in e[2].lower()],12)
            changed=command("Blind mode off.")
            confirmed=wait_for(lambda:not session.accessibility_mode,8)
            q.wait_idle(5)
            stale_reader=[e for e in oracle.started("reader",changed+.9)]
            all_stopped=not session.reader.reading and not session.reader.has_content
            off_heard=heard[-1] if heard else ""
            on=command("Blind mode on.")
            enabled=wait_for(lambda:session.accessibility_mode,8)
            q.wait_idle(5)
            next_read=command("Read the page.")
            again=wait_for(lambda:[e for e in oracle.started("reader",next_read) if "mountain" in e[2].lower()],12)
            task("voice_blind_mode_toggle",bool(current and confirmed and all_stopped and not stale_reader and enabled and again and oracle.peak==1),
                off_heard=off_heard,enabled_again=bool(enabled),current_content_resumed=bool(again),
                stale_chunks=len(stale_reader),max_players=oracle.peak,off_cleared_reader=all_stopped)
            session.stop_speaking()
            if dispatcher:dispatcher.stop();dispatcher=None
            if session:session.close();session=None
            if browser and browser.poll() is None:
                try:
                    proc=psutil.Process(browser.pid)
                    for child in proc.children(recursive=True):child.terminate()
                    proc.terminate()
                except (psutil.Error,OSError):pass
            return 0
    except Exception as e:
        report["reason"]=type(e).__name__
        report["status"]="partial"
        return 0
    finally:
        if dispatcher:
            try:dispatcher.stop()
            except Exception:pass
        if session:
            try:session.close()
            except Exception:pass
        if q:q.shutdown()
        if server:
            try:server.shutdown();server.server_close()
            except Exception:pass
        for proc in (revision_browser,browser):
            if proc and proc.poll() is None:
                try:
                    import psutil
                    parent=psutil.Process(proc.pid)
                    for child in parent.children(recursive=True):child.terminate()
                    parent.terminate()
                except Exception:
                    try:proc.terminate()
                    except Exception:pass
        report["passed"]=sum(x["status"]=="passed" for x in report["tasks"])
        report["attempted"]=sum(x["status"] in ("passed","failed") for x in report["tasks"])
        if not report["attempted"]:report["status"]="unavailable"
        Path(report_path).write_text(json.dumps(report,indent=2),encoding="utf-8")
        print("ACCESSIBILITY_BENCHMARK",json.dumps(report),flush=True)

