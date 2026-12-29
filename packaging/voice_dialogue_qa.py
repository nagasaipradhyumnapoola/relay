"""Additional acceptance for the exact Windows v0.9.0 source, on a disposable runner."""
import json, os, re, sys, time
from pathlib import Path
import numpy as np
from relay.audio import WhisperSTT, make_tts
from relay.audio.speech import SpeechQueue
from relay.agent.accessibility_benchmark import AudioOracle, pcm16, wait_for
from relay.core import EventBus
from relay.loop import Dispatcher, VoiceLoop
from relay.session import Session
from relay.system.apps import AppCatalog
if os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1" or sys.platform!="win32":
    raise SystemExit("Requires disposable Windows.")
report={"scope":"Actual Windows v0.9.0 source. Offline model, production voice dispatcher and timed PCM sink; not physical speaker/microphone.","tasks":[]}
oracle=AudioOracle();q=SpeechQueue(make_tts(),player=oracle.play,event_sink=oracle.event)
bus=EventBus();s=Session(speech=q,speak=q.say,bus=bus,db_path=":memory:",apps=AppCatalog(entries=[]))
d=Dispatcher(s);stt=WhisperSTT();heard=[];bus.subscribe("voice.heard",lambda e:heard.append(e.data.get("text","")))
v=VoiceLoop(d.submit,stt=stt,speech=q,bus=bus,threaded=False,interrupt=s.stop_speaking);v.headphones=True
def run_voice(prompt):
    audio,sr=make_tts().synth_to_array(prompt)
    at=time.perf_counter()
    v.on_utterance(pcm16(audio,sr),True)
    return at
def reply(prompt,expected):
    q.interrupt();q.wait_idle(5)
    at=run_voice(prompt)
    ok=wait_for(lambda:not d.busy and bool(oracle.started("reader",at)),90)
    q.wait_idle(20)
    events=oracle.started("reader",at)
    transcripts=[]
    for t,a,sr in list(oracle.samples):
        if t>=at and len(a)/sr>.5:
            audio=np.frombuffer(pcm16(a,sr),dtype=np.int16).astype(np.float32)/32768
            transcripts.append(stt.transcribe_content(audio,beam_size=5))
    spoken=" ".join(e[2] for e in events);audible=" ".join(transcripts)
    history=list(s.assistant.history)
    passed=bool(ok and s.uses_local_ai() and re.search(expected,spoken,re.I) and re.search(expected,audible,re.I) and history and re.search(expected,history[-1].get("content",""),re.I))
    return {"prompt":prompt,"passed":passed,"heard":heard[-1] if heard else "","model_reply":spoken,"decoded_pcm":audible,"voice_to_answer_seconds":round(events[0][3]-at,3) if events else None}
try:
    assert s.reload_assistant() and s.uses_local_ai(),"process-owned model unavailable"
    q.wait_idle(10)
    report["tasks"].append(reply("What is the capital city of Japan?",r"\bTokyo\b"))
    report["tasks"].append(reply("What country is that city in?",r"\bJapan\b"))
    # A third natural question followed by an explicit stop while real TTS plays.
    q.interrupt();at=run_voice("Explain why the sky appears blue.")
    playing=wait_for(lambda:oracle.started("reader",at),75)
    cut=time.perf_counter()
    if playing:s.stop_speaking()
    stopped=wait_for(lambda:any(not e[4].get("completed") for e in oracle.ended("reader",at)),5)
    wait_for(lambda:not d.busy,20);q.wait_idle(4)
    stale=[e for e in oracle.started("reader",at) if e[3]>cut+.25]
    report["tasks"].append({"name":"spoken_answer_interruption","passed":bool(playing and stopped and not stale and oracle.peak==1),"stale_parts":len(stale),"max_players":oracle.peak})
except Exception as e:
    report["error"]=type(e).__name__+": "+str(e)[:150]
finally:
    d.stop();s.close();q.shutdown()
    report["passed"]=sum(bool(t.get("passed")) for t in report["tasks"])
    report["attempted"]=len(report["tasks"])
    Path("VOICE_DIALOGUE_RESULTS.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
raise SystemExit(0 if report["passed"]==3 and "error" not in report else 1)
