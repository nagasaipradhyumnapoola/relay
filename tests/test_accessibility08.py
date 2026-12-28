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
