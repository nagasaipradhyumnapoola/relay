"""Independent real model -> voice -> contextual follow-up -> interruption QA.

The PCM sink measures scheduling and cancellation without claiming that this
exercises a physical microphone or speaker. Only disposable native runners.
"""
from __future__ import annotations
import json, os, re, sys, time
from pathlib import Path

def run(report_path):
    if os.environ.get("RELAY_BENCHMARK_DISPOSABLE")!="1" or sys.platform not in ("win32","darwin"):
        return 2
    import numpy as np
    from relay.audio import WhisperSTT,make_tts
    from relay.audio.speech import SpeechQueue
    from relay.agent.accessibility_benchmark import AudioOracle,pcm16,wait_for
    from relay.core import EventBus
    from relay.loop import Dispatcher,VoiceLoop
    mac=sys.platform=="darwin"
    report={"platform":sys.platform,"scope":"Packaged offline model, production voice dispatcher, actual TTS and timed PCM sink; not physical speaker/microphone.","tasks":[]}
    oracle=AudioOracle();bus=EventBus();q=None;s=None;d=None
    try:
        if mac:
            from relay.macos.session import MacSession,MacTTS
            tts=MacTTS();q=SpeechQueue(tts,player=oracle.play,event_sink=oracle.event)
            s=MacSession(speech=q,bus=bus);s.accessibility_mode=False
            assert s.local_runtime.start() is not None
        else:
            from relay.session import Session
            from relay.system.apps import AppCatalog
            tts=make_tts();q=SpeechQueue(tts,player=oracle.play,event_sink=oracle.event)
            s=Session(speech=q,speak=q.say,bus=bus,db_path=":memory:",apps=AppCatalog(entries=[]))
            s.accessibility_mode=False;s.runner.screen_narration=False
            assert s.reload_assistant() and s.uses_local_ai()
        d=Dispatcher(s);stt=WhisperSTT();heard=[]
        bus.subscribe("voice.heard",lambda e:heard.append(e.data.get("text","")))
        v=VoiceLoop(d.submit,stt=stt,speech=q,bus=bus,threaded=False,interrupt=s.stop_speaking);v.headphones=True
        q.wait_idle(10)
        def voice(prompt):
            audio,sr=tts.synth_to_array(prompt)
            at=time.perf_counter();v.on_utterance(pcm16(audio,sr),True);return at
        def reply(prompt,expected):
            q.interrupt();q.wait_idle(5)
            at=voice(prompt)
            ok=wait_for(lambda:not d.busy and bool(oracle.started("requested",at)),100)
            q.wait_idle(25)
            events=oracle.started("requested",at);transcripts=[]
            for t,a,sr in list(oracle.samples):
                if t>=at and len(a)/sr>.2:
                    audio=np.frombuffer(pcm16(a,sr),dtype=np.int16).astype(np.float32)/32768
                    transcripts.append(stt.transcribe_content(audio,beam_size=5))
            spoken=" ".join(e[2] for e in events);audible=" ".join(transcripts)
            history=list(s._dialogue if mac else s.assistant.history)
            passed=bool(ok and s.uses_local_ai() and re.search(expected,spoken,re.I) and re.search(expected,audible,re.I) and history and re.search(expected,history[-1].get("content",""),re.I))
            return {"prompt":prompt,"passed":passed,"heard":heard[-1] if heard else "","model_reply":spoken,"decoded_pcm":audible,"voice_to_answer_seconds":round(events[0][3]-at,3) if events else None}
        report["tasks"].append(reply("What is the capital city of Japan?",r"\bTokyo\b"))
        report["tasks"].append(reply("What country is that city in?",r"\bJapan\b"))
        q.interrupt();at=voice("Explain why the sky appears blue.")
        playing=wait_for(lambda:oracle.started("requested",at),90)
        cut=time.perf_counter()
        if playing:s.stop_speaking()
        stopped=wait_for(lambda:any(not e[4].get("completed") for e in oracle.ended("requested",at)),5)
        wait_for(lambda:not d.busy,20);q.wait_idle(4)
        stale=[e for e in oracle.started("requested",at) if e[3]>cut+.25]
        report["tasks"].append({"name":"spoken_answer_interruption","passed":bool(playing and stopped and not stale and oracle.peak==1),"stale_parts":len(stale),"max_players":oracle.peak})
    except Exception as e:
        report["error"]=type(e).__name__+": "+str(e)[:150]
    finally:
        if d:d.stop()
        if s:s.close()
        if q:q.shutdown()
        report["passed"]=sum(bool(t.get("passed")) for t in report["tasks"]);report["attempted"]=len(report["tasks"])
        Path(report_path).write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
    return 0 if report["passed"]==3 and "error" not in report else 1
