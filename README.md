# Relay — Windows and macOS

## The Problem

For blind and visually impaired users, navigating software designed around visual interfaces can be difficult or inaccessible. Existing voice assistants often answer questions but cannot reliably carry out actions on a computer.

## What We Are Building

Relay is a voice-first Windows and macOS assistant that reads the screen, explains changes, navigates applications and carries out requested actions. It checks what actually happened instead of simply claiming success, and asks for permission before consequential actions.

**Status:** Development-stage accessibility assistant. Real-world reliability and usability remain subject to testing.


[Download Relay for Windows (unsigned setup EXE)](https://github.com/nagasaipradhyumnapoola/relay/releases/latest/download/Relay-Setup.exe). No mandatory account, model download or API key.

See [implementation and measured limitations](docs/FRONTIER_AGENT_RESEARCH.md).


## macOS

Relay's Mac menu-bar app uses the shared goal-directed planner, reading attention engine, offline speech recognition and speech scheduler, with native macOS Accessibility and Quartz input. Apple Silicon uses Metal inference; Intel uses CPU inference. [Apple Silicon installer](https://github.com/nagasaipradhyumnapoola/relay/releases/download/mac-v0.9.2/Relay-Mac-Apple-Silicon.dmg) and [Intel installer](https://github.com/nagasaipradhyumnapoola/relay/releases/download/mac-intel-v0.9.2/Relay-Mac-Intel.dmg). Mac installers publish separately on [Releases](https://github.com/nagasaipradhyumnapoola/relay/releases) after packaged checks pass, without changing the Windows latest download.

Open the DMG, drag Relay into Applications, and grant the operating system's Accessibility, Microphone and Screen Recording permissions. These are mandatory OS consent steps, not API-key configuration. The Mac app uses free ad-hoc signing, not Apple notarization. Say “Relay”, hold Control+Shift+Space, or use the small menu-bar icon. Use “blind mode on/off”, “stop speaking”, “cancel computer task” and “resume computer task”. Optional API credentials are stored in Keychain from the compact Settings dialog.

Source on macOS: use Python 3.12, install `packaging/mac-requirements.txt`, install Relay with `pip install -e .`, run `python packaging/fetch_mac_models.py` once, then `python -m relay`. User installers bundle these assets.

The shared planner is not a claim of frontier-agent parity. Hosted Mac validation measures the actual packaged model and acoustic loop; access to a live native UI requires system permissions and independent human usability trials remain necessary.


**Quiet screen control (next installer candidate):** use the Auto-read button or say “screen narration off/on” to toggle automatic screen descriptions independently of blind mode. Relay still perceives and controls the current app and speaks explicit reading, answers and safety confirmations. The setting is saved locally; the built-in model has no service usage quota. New packaged releases require native test gates.
