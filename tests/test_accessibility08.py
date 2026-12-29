"""Deterministic regression tests for the actual Relay playback scheduler."""
import threading
import time

import numpy as np

from relay.audio.speech import SpeechQueue
from relay.reading.reader import Reader


class TTS:
    def synth_to_array(self, text):
        return np.ones(100, dtype=np.float32), 1000


def until(predicate, timeout=3):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if predicate():
            return True
        time.sleep(.005)
    return False


class Harness:
    def __init__(self):
        self.events = []
        self.active = 0
        self.peak = 0
        self.q = SpeechQueue(TTS(), player=self.play, event_sink=self.event)

    def event(self, event, cat, text, at, data):
        self.events.append((event, cat, text, at, data))

    def play(self, audio, sr, stop):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            stop.wait(.11)
        finally:
            self.active -= 1

    def started(self):
        return [event[2] for event in self.events if event[0] == "play_start"]


def test_interrupt_discards_prefetched_audio_exactly_once():
    h = Harness(); done = []
    try:
        h.q.say("old one", lambda x: done.append(("one", x)), category="reader")
        h.q.say("old two", lambda x: done.append(("two", x)), category="reader")
        assert until(lambda: "old one" in h.started())
        h.q.cancel_categories("reader")
        h.q.say("fresh", lambda x: done.append(("fresh", x)))
        assert h.q.wait_idle(3)
        assert h.started() == ["old one", "fresh"]
        assert sorted(done) == [("fresh", True), ("one", False), ("two", False)]
        assert h.peak == 1
    finally:
        h.q.shutdown()


def test_background_burst_does_not_interrupt_reading_or_play_later():
    h = Harness()
    try:
        h.q.say("reading", category="reader")
        for n in range(40):
            h.q.say(f"focus {n}", category="ambient")
            h.q.say(f"progress {n}", category="progress")
        assert h.q.wait_idle(3)
        assert h.started() == ["reading"]
    finally:
        h.q.shutdown()


def test_critical_preempts_reader_without_overlap():
    h = Harness()
    try:
        h.q.say("reading", category="reader")
        h.q.say("pending read", category="reader")
        assert until(lambda: h.started() == ["reading"])
        h.q.say("Permission required", category="critical")
        assert h.q.wait_idle(3)
        assert h.started() == ["reading", "Permission required"]
        assert h.peak == 1
    finally:
        h.q.shutdown()


def test_mic_holds_answers_but_discards_stale_focus():
    h = Harness()
    try:
        h.q.set_listening(True)
        h.q.say("stale focus", category="ambient")
        h.q.say("answer", category="requested")
        time.sleep(.15)
        assert h.started() == []
        assert not h.q.is_speaking
        h.q.set_listening(False)
        assert h.q.wait_idle(3)
        assert h.started() == ["answer"]
    finally:
        h.q.shutdown()


def test_revision_guard_rechecked_and_cancels_stale():
    h = Harness(); valid = threading.Event(); valid.set()
    try:
        h.q.say("current", category="requested")
        h.q.say("old page", valid=valid.is_set, category="reader")
        assert until(lambda: h.started() == ["current"])
        valid.clear()
        assert h.q.wait_idle(3)
        assert h.started() == ["current"]
    finally:
        h.q.shutdown()


def test_prefetch_reader_pause_and_resume_preserves_order():
    h = Harness()
    r = Reader(lambda text, callback: h.q.say(text, callback, category="reader"),
               lambda _: None, interrupt=lambda: h.q.cancel_categories("reader"), prefetch=2)
    parts = ["First paragraph which contains enough text to stand by itself and not merge.",
             "Second paragraph which contains enough text to stand by itself and not merge.",
             "Third paragraph which contains enough text to stand by itself and not merge."]
    try:
        r.load("\n\n".join(parts)); r.read_all(intro=False)
        assert until(lambda: h.started() == [parts[0]])
        r.stop()
        assert h.q.wait_idle(3)
        assert r.pos == 0 and not r.reading
        assert r.resume()
        assert h.q.wait_idle(3)
        assert h.started() == [parts[0], *parts]
        assert r.pos == 3 and not r.reading
    finally:
        h.q.shutdown()


def test_scoped_stop_does_not_discard_confirmation():
    h = Harness()
    try:
        h.q.set_listening(True)
        h.q.say("old page", category="reader")
        h.q.say("confirm this operation", category="confirmation")
        h.q.cancel_categories("reader")
        h.q.set_listening(False)
        assert h.q.wait_idle(3)
        assert h.started() == ["confirm this operation"]
    finally:
        h.q.shutdown()


def test_outcome_supersedes_stale_preview():
    h = Harness()
    try:
        h.q.say("Going to click", category="progress")
        assert until(lambda: h.started() == ["Going to click"])
        h.q.say("Old pending preview", category="progress")
        h.q.say("Clicked", category="task")
        assert h.q.wait_idle(3)
        assert h.started() == ["Going to click", "Clicked"]
        assert h.peak == 1
    finally:
        h.q.shutdown()


def test_transient_uia_proxy_cannot_invalidate_same_foreground_read():
    from relay.session import Session
    from relay.reading.attention import Attention
    s=Session.__new__(Session)
    scope=(10,"msedge.exe","Article")
    s._reading_scope=scope
    s._reading_attention=Attention(scope,(("Article","old-proxy"),),())
    s._reading_revision="known-body"
    s._reading_recheck=__import__("threading").Event()
    s.screen_scope=lambda:scope
    assert not s._reading_attention_changed(Attention((99,"msedge.exe","Transient"),(),()))
    assert not s._reading_attention_changed(Attention(scope,(("Article","new-proxy"),),()))
    assert not s._reading_attention_changed(Attention(scope,(("Different tab","new"),),()))
    assert s._reading_recheck.is_set()
    s._reading_revision=None
    assert s._reading_attention_changed(Attention(scope,(("Different tab","new"),),()))
    s.screen_scope=lambda:(11,"msedge.exe","Other")
    assert s._reading_attention_changed(Attention(scope,(("Article","new-proxy"),),()))


def _mock_read_skill(bodies, scope_changes=False):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    from relay.skills import Skills
    scope=(1,"msedge.exe","Article")
    current=iter(bodies)
    original=bodies[0]
    observer=Mock(side_effect=AssertionError("transient UIA identities must not veto a direct read"))
    s=NS(screen_scope=Mock(side_effect=([scope,scope,(2,"other.exe","Other")] if scope_changes else None),
                           return_value=scope),
         worker=NS(run=lambda getter,timeout:(getter(),True),observe_fresh=observer),
         start_reading=Mock())
    skill=Skills.__new__(Skills)
    skill.s=s
    skill.say=Mock()
    skill._document_source=lambda:("Article",original,lambda:next(current))
    return skill,s


def test_initial_read_confirms_document_not_transient_uia_identity():
    body="A long visible article about a green bird in a garden. This is the currently requested document."
    skill,s=_mock_read_skill([body,body])
    from types import SimpleNamespace
    skill.k_read_all(SimpleNamespace(slots={}))
    assert s.start_reading.call_args.args[0]==body


def test_initial_read_reacquires_changed_same_title_body():
    old="An old article describing the quiet river and a yellow boat. It must not be spoken after navigation."
    new="A new article describing a snowy mountain and a green train. It must be spoken only after confirmation."
    skill,s=_mock_read_skill([old,new,new])
    from types import SimpleNamespace
    # The first probe sees the new revision immediately after acquisition.
    skill._document_source=lambda:("Article",old,lambda:next(revisions))
    revisions=iter([new,new])
    skill.k_read_all(SimpleNamespace(slots={}))
    assert s.start_reading.call_args.args[0]==new


def test_initial_read_does_not_speak_after_real_window_switch():
    body="A long visible article about a green bird in a garden. This is the currently requested document."
    skill,s=_mock_read_skill([body,body],scope_changes=True)
    from types import SimpleNamespace
    skill.k_read_all(SimpleNamespace(slots={}))
    s.start_reading.assert_not_called()

def test_auto_narration_voice_commands_do_not_trigger_pc_actions():
    from relay.intent import parse, Kind
    for text,state in [("Screen narration off.","off"),("turn on automatic screen narration","on"),
                       ("toggle auto reading","toggle"),("automatic screen narration status","status")]:
        intent=parse(text)
        assert intent.kind==Kind.AUTO_NARRATION and intent.get("state")==state
    assert parse("read the page").kind!=Kind.AUTO_NARRATION

def test_screen_narration_only_mutes_ambient_not_requested_or_safety():
    from relay.planner.runner import TransparentRunner
    from relay.narration.policy import Priority
    h=Harness()
    try:
        runner=object.__new__(TransparentRunner)
        runner.mode="guided";runner.screen_narration=False;runner._speak=h.q.say;runner.bus=None;runner.batch_mode=False
        runner.say("Unrequested change",Priority.FOCUS)
        runner.say("Unrequested delta",Priority.TASK,category="ambient")
        runner.say("Read on request",Priority.REQUESTED)
        assert h.q.wait_idle(3)
        runner.say("Permission required",Priority.CONFIRMATION)
        assert h.q.wait_idle(3)
        assert h.started()==["Read on request","Permission required"]
        assert h.peak==1
    finally:h.q.shutdown()

def test_windows_auto_narration_persisted_independently():
    from relay.session import Session
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    s=object.__new__(Session);s.accessibility_mode=True;s.auto_narration=True;s.runner=NS(screen_narration=True)
    s.speech=Mock();s.store=Mock();s.worker=NS(live=None);s.reader=Mock();s.say=Mock();s._emit=Mock()
    s.set_auto_narration(False)
    assert s.accessibility_mode and not s.screen_narration_enabled and not s.runner.screen_narration
    s.speech.cancel_categories.assert_called_once_with("ambient")
    s.reader.clear.assert_not_called()
    s.store.set_pref.assert_called_with("auto_screen_narration","0")
    s.set_auto_narration(True)
    assert s.screen_narration_enabled
    s.accessibility_mode=False
    assert not s.screen_narration_enabled

def test_narration_retry_requires_confirmed_setting_and_direction():
    from relay.audio.navigation import narration_retry_direction,exact_narration_retry
    assert narration_retry_direction("screen eration off.")=="off"
    assert narration_retry_direction("Screen the ratio on.")=="on"
    assert narration_retry_direction("screen recording on")==None
    assert narration_retry_direction("screen rotation off")==None
    assert narration_retry_direction("screen narration off")==None
    assert exact_narration_retry("screen narration off.","off")=="screen narration off."
    assert exact_narration_retry("screen narration on.","off") is None
    assert exact_narration_retry("turn off screen","off") is None

def test_narration_retry_runs_same_audio_without_guessing():
    from relay.loop import VoiceLoop
    from unittest.mock import Mock
    class STT:
        def transcribe(self,audio):return "screen eration off"
        def transcribe_command(self,audio):return "screen eration off"
        def transcribe_content(self,audio,beam_size):return "screen narration off"
    dispatched=Mock()
    loop=VoiceLoop(dispatched,stt=STT(),threaded=False)
    loop.on_utterance(np.ones(16000,dtype=np.int16).tobytes(),True)
    dispatched.assert_called_once_with("screen narration off")
