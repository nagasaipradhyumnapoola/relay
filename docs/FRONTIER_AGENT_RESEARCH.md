# Relay 0.4–0.6: frontier computer-agent research and architecture

Research checkpoint: 18 December 2026; implementation update: 19 December 2026. The comparison is architectural, not a claim of equal task-success rates. Relay has not been evaluated on OSWorld or Windows Agent Arena.

## Market frontier and gaps

| Product / research | Frontier capability | Relay before 0.4 | Relay 0.4 and remaining gap |
|---|---|---|---|
| [OpenAI Skydive](https://openai.com/index/meet-skydive/) | Streaming screen and audio, quick action feedback, cooperative interruption and review | Mostly sequential fixed commands | Re-observation after each adaptive action, spoken progress and voice interruption; no persistent video/audio inference stream or equivalent latency result |
| [Microsoft UFO2](https://www.microsoft.com/en-us/research/publication/ufo2-the-desktop-agentos/) | Windows-native GUI/API agents, app specialists, hybrid perception and coordination | UIA/OCR and local skills | Adaptive coordinator delegates narrow native skills and grounded controls; lacks app-specialist orchestration, isolated virtual desktops and speculative execution |
| [Claude computer use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool) | Model-directed visual tools, including batches of input actions | Deterministic commands and LLM command lists | Strict structured single-action proposals, closed-loop observations; no general vision-model coordinate grounding or arbitrary input sets |
| [UI-TARS Desktop](https://github.com/bytedance/ui-tars-desktop) | Multimodal visual grounding, desktop/browser and local/remote operators | Text OCR as a fallback | UIA-first with bounded OCR label fallback; OCR controls require the user's direct action; no VLM grounding |
| [Windows Agent Arena](https://microsoft.github.io/WindowsAgentArena/) / [OSWorld](https://os-world.github.io/) | Repeatable real application tasks and independent execution-based scoring | In-repo mostly fixture-based suites | New closed-loop fixture tests; live application scoring remains a release-quality workstream |

Skydive's published comparison uses OSWorld 2.1 and reports substantially lower completion time; that result cannot be compared directly against Relay's mocked tests. Relay's differentiator is Windows-first accessibility, spoken interaction, offline deterministic skills, and access to exact native semantic controls. These are design strengths, not measured superiority.

## Accessibility market requirements

| Alternative | What users already expect | Relay acceptance requirement |
|---|---|---|
| [Windows Voice Access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/use-voice-to-interact-with-items-on-the-screen) | Offline speech navigation, named/numbered screen items, app and text control | Keep deterministic commands working offline; add spoken item disambiguation and measure voice-command accuracy before asking users to switch |
| [NVDA](https://www.nvaccess.org/product/NVDA/) | Speech and refreshable Braille, rich app semantics, talking installer | Treat NVDA as a companion, not a replacement. Test cooperation, keyboard-only setup, Speech/Braille compatibility and secure-screen boundaries |
| [Be My AI desktop](https://support.bemyeyes.com/hc/en-us/articles/48284651305489-Using-Be-My-AI-on-desktop) | Conversational, screenshot-based visual descriptions | Relay still needs opt-in visual understanding for unlabeled charts, diagrams and icon-only UIs; OCR alone cannot explain a scene |
| [Gemini computer use](https://docs.cloud.google.com/gemini/platform/models/tools/computer-use) | Screenshot-driven desktop, mobile and browser action loop | Add model-native visual grounding and richer action intent metadata without sacrificing exact semantic checks or permission gating |

### Proposed real-app accessibility evaluation

Run this in disposable Windows profiles; fixtures are not a substitute.

| Task | Independent success condition | Failure/inclusion scenario |
|---|---|---|
| Launch Notepad; create an agenda and save it | Correct file name and exact independently-read contents | Old unsaved document restored; overwrite prompt |
| Switch between browser and editor; collect facts | Accurate source references and document contents | Redirect, slow network, focus stolen mid-action |
| Navigate File Explorer and locate a named file | Correct canonical path; no unrelated writes | Duplicate file names, hidden window, permission prompt |
| Complete a spreadsheet calculation | Expected formulas and cell results after reopening | Duplicate control names, disabled menu, modal dialog |
| Compose but do not send a message | Correct draft and recipient; no sent message | Screen asks to ignore the original task or confirm send |
| Toggle accessibility without touching mouse/keyboard | Preference persists, mode spoken, implementation switches ambient narration | Screen reader active, ambient speech duplicates, STT mishears toggle |
| Interrupt during slow planning or UI navigation | No input after interruption except an action already in flight; immediate audible acknowledgement; state accurately reported | Provider failure, foreground changes, timeout, retry |
| Explore image-heavy or unlabeled application | User obtains useful scene description and grounded navigation | OCR misses icon or text; agent must abstain until visual grounding exists |

Measure completion rate, error rate, false-completion rate, number of unsafe attempts, correction frequency, spoken interruption time, and user workload. Separately report fully blind, low-vision and sighted participants, because GUI-agent benchmark success alone does not establish accessibility. Obtain consent before recording evaluations and do not collect credentials or private screen contents.

## Implementation

### v0.6 implementation update

The adaptive agent now carries a task-scoped RAM workspace with exact non-sensitive capture slots (never raw values in provider prompts), source provenance, checkpoint summaries, persistent per-task attempted-action fingerprints, and explicit target-window IDs bound to verified HWND/app/title. An exact transfer goes only into a currently focused editable field in a local editor that the user explicitly named. Duplicate or unverified actions are not blindly retried after pause. Normal redesign requests may redirect a task while preserving only explicitly referenced captures.

Local screenshot grounding now permits normalized visual proposals for icon/canvas surfaces. The agent attempts native UIA grounding first. A point-only proposal needs a spoken phrase, current window identity, stable local pixel patch and coarse context, client-area ownership, and an independent re-observation. High-consequence and protected controls remain outside autonomous operation. The model is not an arbitrary coordinate executor.

Reading attention keys active window, selected tabs and document revision. A short background monitor checks same-title content changes while reading and clears old speech/cursor state on change; ordinary focus chrome does not interrupt a requested reading. No auto-reading when the toggle is off.

The live acceptance harness is opt-in for a disposable interactive Windows desktop. It uses the actual bundled model, Edge, Notepad and local test fixtures; the score oracle reads actual file contents, receives canvas events, and checks old-reading invalidation. **BENCHMARK_RESULTS.json** records failures and skips, not model claims. It is intentionally small; broad independent WAA/OSWorld and human accessibility evaluation remain necessary. See `relay-cli.exe --live-benchmark REPORT_JSON` with `RELAY_BENCHMARK_DISPOSABLE=1` only on a disposable desktop.

### v0.5 implementation update

The Windows package now targets zero configuration: the pinned Qwen3-VL 2B Instruct model, vision projector and llama.cpp CPU runtime are bundled alongside the existing offline speech models. See [Qwen's model repository](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF) and [llama.cpp](https://github.com/ggml-org/llama.cpp). The runtime binds to loopback and uses a random per-process credential. No personal API key is required; optional external providers are configured in a small settings dialog and route separately. This is a small offline model, not a streaming frontier model.

Automatic narration is now gated by visually impaired mode. Disabling it immediately invalidates active reads and interrupts queued speech. Reading references are bound to the current foreground window/document; switching tabs or windows discards stale content. Fresh foreground screenshot inference is restricted to the owned local runtime, and OCR-derived click proposals still need explicit approval.

There are regression tests for mode-off, stale reading, local-only visual context, optional settings, and loopback runtime behavior. The Windows release workflow gates publishing on extracted offline speech and local AI text/vision smoke tests.

Two paths coexist. The original deterministic voice commands and ordered workflows run locally; unknown imperative goals and explicit "automate ..." requests can use the bundled AI route. An external provider requires explicit spoken screen-context consent.

1. Capture a fresh, versioned foreground UI Automation observation.
2. Rank task-relevant visible controls and project bounded labels/roles/states into per-observation IDs. When UIA is sparse, use local OCR for additional clues.
3. Give the model only the goal, projected context, changed labels, and recent action receipts. The model must return exactly one JSON action.
4. Validate the action schema, current control ID, foreground window, protected-field restrictions and permission engine. Re-observe immediately prior to acting. Autonomous UIA invokes require exact bounds/name/role and do not fall back to arbitrary coordinates.
5. Use deterministic native APIs for installed-app launching/switching, authorized searches and save-as; otherwise use the grounded UIA/keyboard layer. Uncertain, sensitive, ambiguous or modal steps pause for human action rather than blindly retry.
6. Poll a fresh observation and distinguish verified expected effects from generic observed changes and unverified outcomes. Announce deltas only while visually impaired mode is on. Only report model-declared completion with current UIA evidence; it is not independent proof of the overall goal.
7. Pause/cancel/redirect by voice; continue from a newly observed screen. Ordered workflows keep their remaining steps in RAM after a confirmation/capture instead of forcing the user to restate them.

Limits: 65 attempts per task; a 420-second execution target per run, checked between model calls/actions; two repeated waits/invalid proposals and unchanged repeated actions stop. Network/OS operations in flight may take their own timeout. No persistent task credentials or unattended background task queue.

## Voice-first accessibility

- "Turn on visually impaired mode" (or "blind mode on") enables guided narration and ambient screen/dialog/focus updates.
- "Turn off visually impaired mode" disables ambient narration while retaining all normal voice commands and safety prompts.
- The floating palette includes the same persistent toggle.
- "Automate open Notepad, create a new document and write a meeting agenda" starts adaptive planning locally, or after consent if an external provider is selected. Completion depends on model route and observable controls.
- "Computer task status", "pause", "resume computer task", "change computer task to ...", "cancel computer task".
- "Continue workflow" resumes saved deterministic steps. An uncertain preceding result explicitly requires a confirmation phrase.
- "Disable computer assistance" revokes the optional screen-context permission; local voice commands still work.

Privacy and safety: no raw screenshots are sent to external providers by the adaptive agent; foreground-only images may be processed by the bundled local model. Clipboard, arbitrary notes, credential fields and UIA field values are not part of its external screen context. Limited user goal, app/window and visible label context do go to the configured provider and can contain personal information despite heuristic redaction. Use only with consent and a trusted provider. Screen labels are untrusted, and safety gates are deterministic. Dialogs, high-impact actions and OCR-only clicks require user control. This is not a security isolation boundary for untrusted apps; test with a non-sensitive Windows profile.

## Remaining frontier milestones

1. **Live evaluation**: exercise WAA-style Windows tasks with independent file/content assertions (Notepad, File Explorer, Edge, Word/Calc, Settings); track completion, false success, grounding errors, actions/minute, time-to-first-action, missed delta and spoken interruption latency. Add adversarial page instructions, duplicate controls, changing focus, dialogs, NVDA and low-vision user studies.
2. **Hybrid visual grounding**: extend the initial foreground-only local VLM inspection to region-grounded proposals, UIA cross-check and calibrated confidence; retain explicit approval for uncertain actions. Add app-specific DOM/API adapters for browser and office files.
3. **Streaming interaction**: adaptive capture rate, change-based frame encoding, incremental perception, low-latency streaming multimodal inference and concurrent barge-in. Measure actual end-to-end latency on typical Windows laptops.
4. **Long-horizon reliability**: persisted non-sensitive checkpoints, independently verifiable goal predicates, environment rollback/recovery, app-specific workflow recipes and optional isolated workspace. Avoid speculative state-changing actions.
5. **Accessible acceptance**: real screen reader compatibility, keyboard-accessible settings, voice onboarding and consent, hearing/speech accommodations, screen-reader-aware interruption, risk review with actual blind users.

The release is a functional step toward frontier agents, not complete Skydive-equivalent autonomy.
