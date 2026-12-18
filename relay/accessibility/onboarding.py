"""Spoken, voice-only onboarding.

A blind user must be able to start RELAY and understand it with no visual step. On
first run RELAY introduces itself, states how to talk to it and stop it, and (if a
screen reader is present) explains how it coexists. The "first run" flag is a small
file in the per-user data dir, so onboarding runs once but can be replayed on
request ("help" / "how do I use you").
"""

from __future__ import annotations

from relay.accessibility.coexist import coexistence_advice, screen_reader_running
from relay.config import user_data_dir


def _flag_path():
    return user_data_dir() / ".onboarded"


def is_first_run() -> bool:
    return not _flag_path().exists()

def mark_onboarded() -> None:
    try:
        _flag_path().write_text("1", encoding="utf-8")
    except OSError:
        pass

def run_onboarding(session) -> None:
    """The conversational onboarding loop."""
    wake = session.store.get_pref("wake_word", default="relay")
    from relay.audio.hotkeys import spoken_combo
    talk = spoken_combo(session.talk_key)
    running, name = screen_reader_running()
    
    if not is_first_run():
        lines = [f"Relay is ready. Press {talk}, or say {wake}, to talk to me."]
        if running:
            lines.append(f"{name} is running too; I'll stay out of its way.")
        for line in lines:
            session.say(line, 2)  # _REQ
        session._rearm_voice()
        return

    # Sensible local defaults. No setup questionnaire, no cloud prompts or
    # clipboard credentials, and no interception of the user's first task.
    session.store.set_pref("cloud_consent", "0")
    session.store.set_pref("agent_screen_consent", "0")
    session.store.set_pref("confirmation", "adaptive")
    lines = [
        "Welcome to Relay. You're ready to use your computer by voice.",
        f"Say {wake} and your request, or hold {talk} to speak. Say stop, cancel, or emergency stop at any time.",
        "For computer tasks, say automate followed by your goal. Say help for more commands, or turn off visually impaired mode for less narration.",
    ]
    if running:
        lines.append(coexistence_advice(name))
    for line in lines:
        session.say(line, 2)
    mark_onboarded()
    session._rearm_voice()
