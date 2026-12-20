"""One output scheduler for speech and cues. Priority, expiry and cancellation are
checked before synthesis AND playback; each active audio item has its own stop
token. Background/ambient events never create an unbounded audible backlog.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from relay.diagnostics import get_logger

log = get_logger("audio.speech")
Player = Callable[[np.ndarray, int, threading.Event], None]
Done = Callable[[bool], None]

# Safety prompts outrank ordinary answers. Progress/focus are replaceable;
# user-requested content and confirmation sequences are ordered.
_RANK = {"critical": 0, "confirmation": 1, "cue": 2, "requested": 3,
         "reader": 3, "task": 4, "progress": 5, "ambient": 6}
_EXPIRY = {"progress": 1.8, "ambient": 1.0, "cue": 1.0}
_EPHEMERAL = {"ambient", "progress"}


def _sounddevice_player(audio: np.ndarray, sr: int, stop: threading.Event) -> None:
    """A dedicated stream per item, not sounddevice's global sd.play singleton.
    Abort the stream on cancellation instead of draining stale audio.
    """
    import sounddevice as sd

    if stop.is_set() or not len(audio):
        return
    data = np.asarray(audio, dtype=np.float32)
    stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32",
                             blocksize=max(128, int(sr * .020)), latency="low")
    try:
        stream.start()
        block = max(128, int(sr * .020))
        for offset in range(0, len(data), block):
            if stop.is_set():
                stream.abort()
                return
            stream.write(data[offset:offset + block].reshape(-1, 1))
        if stop.is_set():
            stream.abort()
        else:
            stream.stop()
    finally:
        stream.close()


@dataclass(eq=False)
class _Item:
    text: str = ""
    audio: Optional[np.ndarray] = None
    sr: int = 0
    on_done: Optional[Done] = None
    category: str = "requested"
    valid: Optional[Callable[[], bool]] = None
    created: float = field(default_factory=time.monotonic)
    sequence: int = 0
    stop: threading.Event = field(default_factory=threading.Event)
    finished: bool = False


class _Deque(deque):
    # Historical diagnostic/test interface.
    def qsize(self):
        return len(self)


class SpeechQueue:
    def __init__(self, tts, player: Optional[Player] = None, emergency=None,
                 event_sink=None) -> None:
        self._tts = tts
        self._player = player or _sounddevice_player
        self._event_sink = event_sink
        self._q = _Deque()
        self._ready = _Deque()
        self._cv = threading.Condition(threading.RLock())
        self._shutdown = False
        self._synth = None
        self._playing = None
        self._listening = False
        self._sequence = 0
        self._last_active = 0.0
        self._synth_thread = threading.Thread(target=self._synth_worker, name="speech-synth", daemon=True)
        self._thread = threading.Thread(target=self._play_worker, name="speech", daemon=True)
        self._synth_thread.start()
        self._thread.start()
        if emergency is not None:
            emergency.register_flush(self.interrupt)

    @property
    def tts(self):
        return self._tts

    def set_tts(self, tts) -> None:
        with self._cv:
            self._tts = tts

    @property
    def is_speaking(self):
        with self._cv:
            if self._playing is not None:
                return True  # until the actual audio device has stopped
            items = [*self._q, *self._ready, self._synth]
            return any(x is not None and self._live(x) and
                       (not self._listening or x.category == "cue") for x in items)

    @property
    def last_active(self):
        with self._cv:
            return time.monotonic() if self._playing is not None else self._last_active

    def _live(self, it):
        ttl = _EXPIRY.get(it.category)
        return (not self._shutdown and not it.stop.is_set() and
                (ttl is None or time.monotonic() - it.created <= ttl))

    @staticmethod
    def _valid(it):
        if it.valid is None:
            return True
        try:
            return bool(it.valid())
        except Exception:
            return False

    def _event(self, name, it, **data):
        """Optional benchmark hook. Never logs private speech text in production."""
        if self._event_sink is not None:
            try:
                self._event_sink(name, it.category, it.text, time.perf_counter(), data)
            except Exception:
                pass

    def _finish(self, it, completed):
        with self._cv:
            if it.finished:
                return
            it.finished = True
        self._event("finish", it, completed=bool(completed))
        if it.on_done is not None:
            try:
                it.on_done(bool(completed))
            except Exception as e:
                log.warning("speech callback failed: %s", e)

    def _cancel_locked(self, predicate, *, include_playing=True):
        dropped = []
        for q in (self._q, self._ready):
            for it in list(q):
                if predicate(it):
                    q.remove(it)
                    it.stop.set()
                    dropped.append(it)
        if self._synth is not None and predicate(self._synth):
            self._synth.stop.set()
            dropped.append(self._synth)
        if include_playing and self._playing is not None and predicate(self._playing):
            self._playing.stop.set()
            # The player owns the completion callback until audio actually stops.
        self._cv.notify_all()
        return dropped

    def _submit(self, it):
        dropped = []
        with self._cv:
            if self._shutdown:
                dropped.append(it)
            else:
                active = [*self._q, *self._ready, self._synth, self._playing]
                # Idle focus must not interrupt or wait behind a requested read,
                # answer, task or conversation. Latest focus wins when idle.
                if it.category == "ambient" and (self._listening or any(
                        x is not None and self._live(x) and x.category not in ("ambient", "cue")
                        for x in active)):
                    dropped.append(it)
                elif it.category == "progress" and (self._listening or any(
                        x is not None and self._live(x) and x.category == "reader"
                        for x in active)):
                    dropped.append(it)
                else:
                    if it.category == "ambient":
                        dropped += self._cancel_locked(lambda x: x.category == "ambient")
                    elif it.category == "progress":
                        # Coalesce rapidly changing progress, preserve an already
                        # audible short announcement until completion.
                        dropped += self._cancel_locked(lambda x: x.category == "progress", include_playing=False)
                        dropped += self._cancel_locked(lambda x: x.category == "ambient")
                    elif it.category in ("critical", "confirmation"):
                        dropped += self._cancel_locked(lambda x: x.category in
                            ("reader", "requested", "task", "progress", "ambient", "cue"))
                    elif it.category in ("requested", "reader", "task"):
                        # An actual answer/result supersedes the preview. Never
                        # announce "going to" after reporting completion.
                        dropped += self._cancel_locked(lambda x: x.category in _EPHEMERAL)
                    self._sequence += 1
                    it.sequence = self._sequence
                    self._q.append(it)
                    self._event("queued", it)
                    self._cv.notify_all()
        for old in dropped:
            old.stop.set()
            self._finish(old, False)

    def say(self, text: str, on_done: Optional[Done] = None, *, category="requested", valid=None):
        if text and text.strip():
            self._submit(_Item(text=text, on_done=on_done, category=category if category in _RANK else "requested", valid=valid))
        elif on_done is not None:
            on_done(True)

    def play(self, audio: np.ndarray, sr: int, on_done: Optional[Done] = None):
        self._submit(_Item(audio=audio, sr=sr, on_done=on_done, category="cue"))

    def cancel_categories(self, *categories):
        with self._cv:
            dropped = self._cancel_locked(lambda x: x.category in categories)
        for it in dropped:
            self._finish(it, False)

    def set_listening(self, listening: bool):
        """Suppress transient narration while the microphone is armed.
        Important responses wait until capture/transcription has ended.
        """
        with self._cv:
            self._listening = bool(listening)
            dropped = self._cancel_locked(lambda x: x.category in _EPHEMERAL) if listening else []
            self._cv.notify_all()
        for it in dropped:
            self._finish(it, False)

    def interrupt(self) -> None:
        with self._cv:
            dropped = self._cancel_locked(lambda x: True)
        for it in dropped:
            self._finish(it, False)

    def wait_idle(self, timeout=30.0):
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                busy = self._playing is not None or any(x is not None and self._live(x)
                        for x in [*self._q, *self._ready, self._synth])
                if not busy:
                    return True
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return False
                self._cv.wait(min(.05, remaining))

    def shutdown(self):
        with self._cv:
            self._shutdown = True
            dropped = self._cancel_locked(lambda x: True)
        for it in dropped:
            self._finish(it, False)

    @staticmethod
    def _order(it):
        return (_RANK[it.category], it.sequence)

    def _take(self, q):
        # Caller owns cv. Remove expired items too, so they receive a callback
        # and cannot leave the user's reader cursor waiting forever.
        stale = next((x for x in q if not self._live(x)), None)
        if stale:
            q.remove(stale)
            return stale
        allowed = [x for x in q if not self._listening or x.category == "cue"]
        if not allowed:
            return None
        it = min(allowed, key=self._order)
        q.remove(it)
        return it

    def _synth_worker(self):
        while True:
            with self._cv:
                while not self._shutdown:
                    # Prefetch at most two audio items, except urgent prompts and
                    # cues may jump a full ready buffer.
                    urgent = any(_RANK[x.category] <= 2 for x in self._q)
                    it = self._take(self._q) if len(self._ready) < 2 or urgent else None
                    if it is not None:
                        self._synth = it
                        tts = self._tts
                        break
                    self._cv.wait(.05)
                else:
                    return
            ok = self._live(it) and self._valid(it)
            if ok and it.audio is None:
                try:
                    it.audio, it.sr = tts.synth_to_array(it.text)
                    ok = bool(len(it.audio) and it.sr > 0)
                except Exception as e:
                    log.warning("speech synthesis failed: %s", e)
                    ok = False
            with self._cv:
                ok = ok and self._live(it)
                if ok:
                    self._ready.append(it)
                self._synth = None
                self._cv.notify_all()
            if not ok:
                self._finish(it, False)

    def _play_worker(self):
        while True:
            with self._cv:
                while not self._shutdown:
                    it = self._take(self._ready)
                    if it is not None:
                        self._playing = it
                        self._cv.notify_all()
                        break
                    self._cv.wait(.05)
                else:
                    return
            completed = False
            try:
                if self._live(it) and self._valid(it) and not it.stop.is_set() and it.audio is not None:
                    self._event("play_start", it, queue_ms=round((time.monotonic()-it.created)*1000, 1))
                    self._player(it.audio, it.sr, it.stop)
                    completed = not it.stop.is_set() and not self._shutdown
                    self._event("play_end", it, completed=completed)
            except Exception as e:
                log.warning("speech playback failed: %s", e)
            finally:
                self._finish(it, completed)
                with self._cv:
                    self._last_active = time.monotonic()
                    self._playing = None
                    self._cv.notify_all()
