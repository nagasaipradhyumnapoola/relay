"""The live voice loop — microphone to command, safely.

Two ways to talk to RELAY, both always available:
  * push-to-talk — press the talk key anywhere, hear the listening chirp, speak;
  * wake word    — say "Relay" first (hands-free; can be turned off).
A bare "Relay" also works: RELAY chirps and listens for the command that follows.

Safety and reliability rules built in here:
  * half-duplex — while RELAY is speaking (plus a short tail) the microphone is
    ignored, so RELAY never hears and obeys its own voice through the speakers;
    pressing the talk key interrupts RELAY and then listens (keyboard barge-in);
  * a pre-roll buffer keeps the ~300 ms before speech was detected, so the first
    syllable (often the wake word itself) isn't clipped;
  * utterances are capped (15 s) so noise can't grow the buffer forever;
  * in open-mic dictation, common recogniser "hallucinations" on noise ("Thank you.")
    are dropped rather than typed into the user's document;
  * low-power listening: the speech model costs the same ~0.4 s of CPU for any clip
    (it pads to a fixed window), so waiting for the wake word must not run it on every
    noise blip. Unprompted sounds are screened first — aggressive VAD, at least 0.45 s
    of actual voice, and louder than the room's measured noise floor. Measured in a
    normal room: this is the difference between ~47% and a few percent of a core.

Commands go through the Dispatcher: one worker runs them in order, but stop / cancel
/ pause / emergency stop are handled immediately — they never wait behind a running
action.
"""

from __future__ import annotations

import collections
import queue
import re
import threading
import time
from typing import Callable

from relay.audio.vad import FRAME_BYTES, SpeechSegmenter
from relay.audio.wake import Command, detect_wake, detect_wake_near_miss, match_command
from relay.diagnostics import get_logger
from relay.intent.normalize import normalize

log = get_logger("loop")

FRAME_S = 0.03
PREROLL_FRAMES = 10  # 300 ms kept before speech onset
MAX_UTTERANCE_S = 15.0
PTT_WAIT_S = 8.0  # after the chirp, how long to wait for speech to start (generous window)
SPEAKING_TAIL_S = 0.20  # short acoustic tail, not a full extra pause after every cue
MIN_VOICED_S = 0.50  # "Relay, …" has at least this much actual voice
MIN_ARMED_VOICED_S = 0.26  # actual spoken commands have at least ~260 ms of voiced frames
MIN_RMS = 0.004  # absolute floor (~ -48 dBFS)
NOISE_MARGIN = 3.2  # speech must be this much louder than the room noise

_HALLUCINATIONS = {
    "",
    "you",
    "thank you",
    "thanks",
    "thank you very much",
    "thanks for watching",
    "thank you for watching",
    "bye",
    "bye bye",
    "so",
    "okay",
    "oh",
    "uh",
    "um",
    "music",
    "applause",
    "silence",
    "the end",
    "subtitles by the amara.org community",
}


def is_hallucination(text: str) -> bool:
    t = re.sub(r"[\[\]()♪*.,!?\"']", " ", (text or "").lower())
    t = " ".join(t.split())
    return t in _HALLUCINATIONS or len(t) < 2


_IMMEDIATE = {Command.EMERGENCY_STOP, Command.STOP_TALKING, Command.CANCEL_TASK, Command.PAUSE}


def immediate_control(text: str) -> str | None:
    """Control words that must act NOW, even while another command is running."""
    low = normalize(text)
    if "emergency" in low:
        return Command.EMERGENCY_STOP
    if len(low.split()) > 3:
        return None
    cmd = match_command(low)
    if cmd in _IMMEDIATE and low.split()[0] in (
        "stop",
        "cancel",
        "never",
        "nevermind",
        "pause",
        "wait",
        "hold",
        "quiet",
        "be",
        "shush",
        "halt",
        "abort",
        "emergency",
    ):
        return cmd
    return None


class Dispatcher:
    """Runs commands one at a time, in order; control words jump the queue."""

    def __init__(self, session) -> None:
        self.session = session
        self._q: "queue.Queue[str | None]" = queue.Queue()
        self._busy = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="dispatch", daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy.is_set() or not self._q.empty()

    def navigation_hints(self, text):
        """Only same-window, unique, allowed native labels can inform an
        explicit click's acoustic retry. No inferred click is executed."""
        from relay.audio.navigation import click_target, nearby_labels
        from relay.safety import Action
        from relay.perception.semantic import ScreenSnapshot
        target=click_target(text)
        snap=getattr(self.session.worker,"live",None)
        if not target or not isinstance(snap,ScreenSnapshot) or snap.dialogs:
            return ()
        if self.session.screen_scope()!=(snap.foreground_hwnd,snap.foreground_app,snap.foreground_title):
            return ()
        labels=[]
        for e in snap.elements:
            if (e.provenance!="uia" or e.role not in ("Button","Hyperlink","MenuItem","TabItem","ListItem")
                    or not e.name or e.states.get("offscreen") or e.states.get("enabled") is False
                    or e.states.get("is_password") or e.states.get("protected")):
                continue
            decision=self.session.engine.classify(Action("invoke",target_app=snap.foreground_app,target_label=e.name,target_role=e.role))
            if decision.allowed and not decision.requires_confirmation:
                labels.append(e.name)
        return nearby_labels(target,labels)

    def submit(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        from relay.intent import Kind, parse
        intent = parse(text)
        if intent.kind==Kind.AGENT_STATUS:
            # Status is read-only and should be answered during a long model call,
            # rather than left behind the task in the dispatcher queue.
            try:
                self.session._handle_agent(intent)
            except Exception as e:
                log.warning("task status failed: %s",type(e).__name__)
            return
        if intent.kind in (Kind.ACCESSIBILITY_MODE, Kind.AUTO_NARRATION) and intent.get("state") != "status":
            try:
                self.session._handle_access(intent)
            except Exception as e:
                log.warning("accessibility toggle failed: %s", type(e).__name__)
            return
        if self._busy.is_set() and text.lower().strip(".!?") in ("cancel computer task", "stop computer task", "cancel agent task"):
            agent = getattr(self.session, "desktop_agent", None)
            if agent and agent.active:
                self.session.cancel.set()
                agent.cancel()
        if immediate_control(text) is not None:
            try:
                self.session.handle(text)  # flips flags / interrupts speech only
            except Exception as e:
                log.warning("control command failed: %s", e)
            return
        if self._busy.is_set():
            agent=getattr(self.session,"desktop_agent",None)
            if agent and agent.active and intent.kind==Kind.AGENT_TASK:
                self.session.cancel.set()
                text="change computer task to "+intent.get("goal",text)
            low = text.lower()
            if low.startswith(("change computer task to ", "redirect computer task to ", "change agent task to ")) or low in ("cancel computer task", "stop computer task", "disable computer assistance"):
                if getattr(self.session, "desktop_agent", None) and self.session.desktop_agent.active:
                    self.session.cancel.set()
            try:
                from relay.narration import policy as pol

                self.session.say(
                    "I'm finishing the previous task; your request is next.",
                    priority=pol.Priority.BACKGROUND,
                )
            except Exception:
                pass
        self._q.put(text)

    def _worker(self) -> None:
        while True:
            text = self._q.get()
            if text is None:
                return
            self._busy.set()
            try:
                self.session.handle(text)
            except Exception as e:  # one bad command must never kill the assistant
                log.exception("command failed: %s", e)
                try:
                    self.session.say(
                        "Sorry, something went wrong with that command. I've stopped it."
                    )
                except Exception:
                    pass
            finally:
                self._busy.clear()

    def stop(self) -> None:
        self._q.put(None)


class VoiceLoop:
    def __init__(
        self,
        dispatch: Callable[[str], None],
        stt=None,
        speech=None,
        wake_required: bool = True,
        bus=None,
        segmenter_factory: Callable[[], SpeechSegmenter] | None = None,
        play_earcon: Callable[[str], None] | None = None,
        say: Callable[[str], None] | None = None,
        open_mic: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        threaded: bool = True,
        interrupt: Callable[[], None] | None = None,
    ) -> None:
        if stt is None:
            from relay.audio import WhisperSTT

            stt = WhisperSTT()

        def _dispatch(text: str, _send=dispatch) -> None:
            if self.bus is not None:  # the palette shows "You: …"
                self.bus.emit("voice.heard", text=text)
            _send(text)

        self.dispatch = _dispatch
        self._navigation_hints=getattr(getattr(dispatch,"__self__",None),"navigation_hints",None)
        # listening on/off (palette switch, "stop listening"); the talk key still works
        self.enabled = True
        self.stt = stt
        # With an online recogniser, the wake word is first checked by this local one,
        # so room conversation is never uploaded — only speech addressed to RELAY.
        self.wake_stt = None
        self.speech = speech
        self.wake_enabled = wake_required
        self.bus = bus
        self._seg_factory = segmenter_factory or SpeechSegmenter
        self._earcon = play_earcon or (lambda name: None)
        self._say = say or (lambda text: None)
        self._open_mic = open_mic or (lambda: False)
        # silence RELAY: the session's stop also cancels a streaming answer and pauses
        # reading; on its own the speech queue would only drop the current sentence
        self._interrupt = interrupt or (
            lambda: self.speech.interrupt() if self.speech is not None else None
        )
        # HEADPHONE MODE: RELAY can't hear itself, so keep listening while it talks and
        # let the user interrupt by voice ("stop", "Relay, ...")
        self.headphones = False
        self._clock = clock
        self._threaded = threaded
        self._lock = threading.Lock()
        self._decode_lock=threading.Lock()
        self._utterance_epoch=0
        self._custom_seg = segmenter_factory is not None
        self._mic = None
        self._armed = False  # listening for a command without a wake word
        self._armed_until = 0.0
        self._silent_tries = 0  # talk key pressed but nothing heard, in a row
        self._noise_rms = 0.0  # running estimate of the room's background level
        self.screened_out = 0  # unprompted sounds dropped before the speech model
        if self.bus is not None:
            self.bus.subscribe("voice.rearm", lambda _e: self.rearm())
        self._reset()

    # ---- state ----
    def _reset(self) -> None:
        if self._custom_seg:
            self.seg = self._seg_factory()
        elif self._armed:  # talk key: sensitive VAD, 4 frames start (no click triggers), 36 frames (~1.1 s) quiet hangover
            self.seg = SpeechSegmenter(aggressiveness=2, start_frames=4, end_frames=36)
        else:  # waiting for the wake word: aggressive, noise-proof, 0.75 s
            self.seg = SpeechSegmenter(aggressiveness=3, start_frames=3, end_frames=25)
        self._preroll: collections.deque[bytes] = collections.deque(maxlen=PREROLL_FRAMES)
        self._buf = bytearray()
        self._in_utt = False
        self._voiced = 0

    @staticmethod
    def _rms(frame: bytes) -> float:
        import numpy as np

        x = np.frombuffer(frame, dtype=np.int16).astype(np.float32)
        return float(np.sqrt(np.mean(x * x))) / 32768.0 if len(x) else 0.0

    def _worth_transcribing(self, pcm: bytes) -> bool:
        """Screen an UNPROMPTED sound before paying for the speech model."""
        if self._voiced * FRAME_S < MIN_VOICED_S:
            return False
        return self._rms(pcm) >= max(MIN_RMS, NOISE_MARGIN * self._noise_rms)

    def _state(self, state: str) -> None:
        if self.speech is not None and hasattr(self.speech,"set_listening"):
            self.speech.set_listening(state in ("listening","transcribing"))
        if self.bus is not None:
            self.bus.emit("voice.state", to=state)

    def _relay_is_talking(self) -> bool:
        if self.speech is None:
            return False
        if self.speech.is_speaking:
            return True
        return (self._clock() - self.speech.last_active) < SPEAKING_TAIL_S

    # ---- push-to-talk ----
    def push_to_talk(self) -> None:
        """Talk key pressed: stop RELAY talking, chirp, and listen for one command."""
        self._interrupt()
        with self._lock:
            self._utterance_epoch+=1
            self._armed = True
            self._reset()
            self._armed_until = self._clock() + PTT_WAIT_S + 0.5
        self._earcon("listen")
        self._state("listening")

    def finish_push_to_talk(self) -> None:
        """Called immediately when talk keys are released during hold-to-talk.
        Finalizes captured speech without waiting for silence timeouts or picking up room noise."""
        pcm = None
        was_armed = False
        with self._lock:
            if not self._armed:
                return
            was_armed = True
            epoch=self._utterance_epoch
            self._armed = False
            # Grab all captured audio
            if len(self._buf) >= int(0.18 / FRAME_S * FRAME_BYTES) or (self._in_utt and len(self._buf) > 0):
                pcm = bytes(self._buf)
            elif self._preroll:
                pcm = bytes(b"".join(self._preroll))
            self._reset()

        if pcm is not None and len(pcm) >= int(0.24 / FRAME_S * FRAME_BYTES):
            self._silent_tries = 0
            self._earcon("heard")
            self._state("transcribing")
            if self._threaded:
                threading.Thread(
                    target=self.on_utterance, args=(pcm, True, epoch), name="stt", daemon=True
                ).start()
            else:
                self.on_utterance(pcm, True, epoch)
        else:
            self._state("idle")

    # ---- audio ----
    def on_frame(self, frame: bytes) -> None:
        if len(frame) != FRAME_BYTES:
            return
        if not self.enabled and not self._armed:  # switched off: only the talk key
            return
        now = self._clock()
        with self._lock:
            epoch=self._utterance_epoch
            if self._relay_is_talking() and not self.headphones:
                if self._in_utt or self._preroll:
                    self._reset()  # never capture RELAY's own voice
                if self._armed:
                    self._armed_until = max(self._armed_until, now + PTT_WAIT_S)
                return
            listening = self._armed or self.wake_enabled or self._open_mic()
            if not listening:
                return
            if self._armed and not self._in_utt and now > self._armed_until:
                self._armed = False
                self._reset()
                timed_out = True
            else:
                timed_out = False
                ev = self.seg.push(frame)
                voiced = getattr(self.seg, "last_speech", True)
                pcm = None
                if not self._in_utt:
                    self._preroll.append(frame)
                    if not voiced and not self._custom_seg:  # learn the room's noise
                        self._noise_rms = 0.95 * self._noise_rms + 0.05 * self._rms(frame)
                    if ev == "start":
                        self._in_utt = True
                        # the consecutive voiced frames that triggered the start
                        self._voiced = getattr(self.seg, "start_frames", 1)
                        self._buf = bytearray(b"".join(self._preroll))
                        self._preroll.clear()
                else:
                    self._buf.extend(frame)
                    self._voiced += 1 if voiced else 0
                    if ev == "end" or len(self._buf) >= MAX_UTTERANCE_S / FRAME_S * FRAME_BYTES:
                        candidate_pcm = bytes(self._buf)
                        was_armed = self._armed
                        if was_armed and not self._custom_seg:
                            is_too_brief = (self._voiced * FRAME_S < MIN_ARMED_VOICED_S)
                            is_too_quiet = (self._rms(candidate_pcm) < MIN_RMS)
                            if is_too_brief or is_too_quiet:
                                if now < self._armed_until:
                                    self._preroll.clear()
                                    self._buf = bytearray()
                                    self._in_utt = False
                                    self._voiced = 0
                                    self.seg = SpeechSegmenter(aggressiveness=2, start_frames=4, end_frames=36)
                                    return
                        pcm = candidate_pcm
                        if (
                            not was_armed
                            and not self._open_mic()
                            and not self._worth_transcribing(pcm)
                        ):
                            self.screened_out += 1
                            pcm = None  # a noise blip: never reaches the model
                        self._armed = False
                        self._reset()
        if timed_out:
            self._earcon("nothing")
            self._state("idle")
            self._silent_tries += 1
            if self._silent_tries >= 2:  # likely a muted / blocked microphone
                self._silent_tries = 0
                self._say(
                    "I'm not hearing anything from the microphone. Check that it "
                    "isn't muted or turned off in Windows privacy settings, then "
                    "speak right after the chirp."
                )
            return
        if pcm is not None:
            self._silent_tries = 0
            if was_armed:
                self._earcon("heard")
            self._state("transcribing")
            if self._threaded:
                threading.Thread(
                    target=self.on_utterance, args=(pcm, was_armed, epoch), name="stt", daemon=True
                ).start()
            else:
                self.on_utterance(pcm, was_armed, epoch)

    def on_utterance(self, pcm_bytes: bytes, prompted: bool = False, epoch=None) -> None:
        # A new talk-key session supersedes a late result from an earlier capture.
        # Serial inference prevents concurrent access to the same STT runtime.
        epoch=self._utterance_epoch if epoch is None else epoch
        with self._decode_lock:
            if epoch!=self._utterance_epoch:
                return
            self._decode_utterance(pcm_bytes,prompted,epoch)

    def _decode_utterance(self, pcm_bytes: bytes, prompted: bool, epoch) -> None:
        import numpy as np

        if not pcm_bytes:
            return
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        gated = False
        try:
            local = self.wake_stt
            if (
                not prompted
                and local is not None
                and local is not self.stt
                and not self._open_mic()
            ):
                local_text = local.transcribe(audio)
                if epoch!=self._utterance_epoch:
                    return
                if self.headphones and self._relay_is_talking() and immediate_control(local_text):
                    self._state("idle")  # "stop" over RELAY: handled on this PC
                    self.on_transcript(local_text, False)
                    return
                woke, rest = detect_wake(local_text)
                if not woke and self.wake_enabled:
                    # "Really, what time is it?" counts only when the rest is a real
                    # command — so room talk that starts with "really" is never uploaded
                    near, near_rest = detect_wake_near_miss(local_text)
                    if near and near_rest:
                        from relay.intent import Kind, parse

                        woke = parse(near_rest).kind != Kind.UNKNOWN
                        rest = near_rest
                if not woke or not self.wake_enabled:
                    self._state("idle")
                    return  # not for RELAY: nothing is uploaded
                if not rest:
                    self._state("idle")
                    self.rearm()
                    return
                prompted = gated = True  # addressed to RELAY: use the online one
            # Explicitly addressed speech should not inherit a wake-word bias.
            decode=self.stt.transcribe
            if prompted and callable(getattr(type(self.stt),"transcribe_command",None)):
                decode=self.stt.transcribe_command
            text=decode(audio)
            # If the explicit click's target sounds similar to a visible low-risk
            # control, re-recognize the SAME audio with its UI vocabulary. This
            # is not fuzzy execution: an exact alternative decode is required.
            from relay.audio.navigation import exact_retry,narration_retry_direction,exact_narration_retry
            refine=getattr(self.stt,"transcribe_navigation",None)
            direction=narration_retry_direction(text) if prompted and not self._open_mic() else None
            if direction and epoch==self._utterance_epoch:
                recognized=None
                # The first pass must sound like this specific setting. Re-run
                # the same audio; never infer a switch from fuzzy text.
                unbiased=getattr(self.stt,"transcribe_content",None)
                if callable(unbiased):
                    try:recognized=exact_narration_retry(unbiased(audio,beam_size=10),direction)
                    except Exception:pass
                if not recognized and callable(refine):
                    try:recognized=exact_narration_retry(refine(audio,("screen narration","automatic screen narration","auto read")),direction)
                    except Exception:pass
                if epoch!=self._utterance_epoch:return
                if not recognized:
                    self._state("idle")
                    self._say("I didn't catch the screen narration setting. Say auto read on or auto read off.")
                    return
                text=recognized
            if (prompted and not self._open_mic() and self._navigation_hints and callable(refine)
                    and epoch==self._utterance_epoch):
                try:
                    hints=self._navigation_hints(text)
                    if hints:
                        alternate=refine(audio,hints)
                        text=exact_retry(text,alternate,hints)
                except Exception:
                    pass  # retain the original unbiased transcript
        except Exception as e:  # a bad decode must not kill the loop
            if epoch!=self._utterance_epoch:
                return
            log.warning("STT failed: %s", e)
            if prompted:
                self._say("Sorry, I couldn't process that. Please try again.")
            self._state("idle")
            return
        if epoch!=self._utterance_epoch:
            return
        if gated:  # drop "Really," the online one also heard
            near, near_rest = detect_wake_near_miss(text or "")
            if near and near_rest and not detect_wake(text)[0]:
                text = near_rest
        self._state("idle")
        self.on_transcript(text, prompted)

    def on_transcript(self, text: str, prompted: bool = False) -> None:
        """Dispatch one recognised utterance. Unprompted speech must start with the
        wake word (or arrive in open-mic dictation); prompted speech (talk key, or
        after a bare 'Relay') is a command as-is."""
        text = (text or "").strip()
        if not text or is_hallucination(text):
            if prompted:
                self._say("I didn't catch that.")
            return
        woke, rest = detect_wake(text)
        if prompted:
            if woke and not rest:
                self._say("Yes? What would you like to do?")
                self.rearm()
                return
            # Capture completion already played the heard cue. Do not enqueue
            # a second cue or stale output ahead of the actual answer.
            if self._relay_is_talking():
                self._interrupt()
            self.dispatch(rest if woke else text)
            return
        if self._open_mic():
            self.dispatch(rest if woke and rest else text)
            return
        talking = self.headphones and self._relay_is_talking()
        if talking and not woke and self.wake_enabled and immediate_control(text):
            self.dispatch(text)  # headphones: a plain "stop" interrupts RELAY
            return
        if not woke and self.wake_enabled:
            near, near_rest = detect_wake_near_miss(text)  # "Really, what time is it?"
            if near and near_rest:
                from relay.intent import Kind, parse

                if parse(near_rest).kind != Kind.UNKNOWN:
                    woke, rest = True, near_rest
        if not self.wake_enabled or not woke:
            log.debug("ignored (not addressed to RELAY)")
            return
        if talking and not (rest and immediate_control(rest)):
            self._interrupt()  # "Relay, ..." over RELAY's own voice: stop first
        if rest:
            self.dispatch(rest)
        else:
            self.rearm()  # "Relay" ... (pause) ... "open notepad"

    def rearm(self) -> None:
        """Arm one listening turn without requiring the wake word.
        Waits for active speech to finish before playing the listening earcon."""
        if not self._threaded or not self._relay_is_talking():
            self._rearm()
            return

        def _arm() -> None:
            if self.speech is not None:
                end_t = time.monotonic() + 10.0
                while self._relay_is_talking() and time.monotonic() < end_t:
                    time.sleep(0.05)
            self._rearm()

        threading.Thread(target=_arm, name="rearm-wait", daemon=True).start()

    def _rearm(self) -> None:
        with self._lock:
            self._armed = True
            self._reset()
            self._armed_until = self._clock() + PTT_WAIT_S + 2.0
        self._earcon("listen")
        self._state("listening")

    # ---- microphone ----
    def run(self, device: int | None = None):
        """Start listening on the default microphone (or ``device``). Returns the
        MicCapture (call .stop() to end). Non-blocking."""
        from relay.audio import MicCapture

        self._mic = MicCapture(self.on_frame, device=device)
        self._mic.start()
        return self._mic

    def restart_mic(self, device: int | None = None) -> None:
        """Reopen the microphone — e.g. a headset became the default input."""
        if self._mic is None:
            return
        self._mic.stop()
        with self._lock:
            self._reset()  # don't join audio from two devices
        self.run(device)

    def stop(self) -> None:
        if self._mic is not None:
            self._mic.stop()
            self._mic = None
