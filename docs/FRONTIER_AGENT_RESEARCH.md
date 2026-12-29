# Relay 0.4: frontier computer-agent research and architecture

Research checkpoint: 18 December 2026. The comparison is architectural, not a claim of equal task-success rates. Relay has not been evaluated on OSWorld or Windows Agent Arena.

## Market frontier and gaps

| Product / research | Frontier capability | Relay before 0.4 | Relay 0.4 and remaining gap |
|---|---|---|---|
| [OpenAI Skydive](https://openai.com/index/meet-skydive/) | Streaming screen and audio, quick action feedback, cooperative interruption and review | Mostly sequential fixed commands | Re-observation after each adaptive action, spoken progress and voice interruption; no persistent video/audio inference stream or equivalent latency result |
| [Microsoft UFO2](https://www.microsoft.com/en-us/research/publication/ufo2-the-desktop-agentos/) | Windows-native GUI/API agents, app specialists, hybrid perception and coordination | UIA/OCR and local skills | Adaptive coordinator delegates narrow native skills and grounded controls; lacks app-specialist orchestration, isolated virtual desktops and speculative execution |
| [Claude computer use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool) | Model-directed visual tools, including batches of input actions | Deterministic commands and LLM command lists | Strict structured single-action proposals, closed-loop observations; no general vision-model coordinate grounding or arbitrary input sets |
| [UI-TARS Desktop](https://github.com/bytedance/ui-tars-desktop) | Multimodal visual grounding, desktop/browser and local/remote operators | Text OCR as a fallback | UIA-first with bounded OCR label fallback; OCR controls require the user's direct action; no VLM grounding |
| [Windows Agent Arena](https://microsoft.github.io/WindowsAgentArena/) / [OSWorld](https://os-world.github.io/) | Repeatable real application tasks and independent execution-based scoring | In-repo mostly fixture-based suites | New closed-loop fixture tests; live application scoring remains a release-quality workstream |

Skydive's published comparison uses OSWorld 2.1 and reports substantially lower completion time; that result cannot be compared directly against Relay's mocked tests. Relay's differentiator is Windows-first accessibility, spoken interaction, offline deterministic skills, and access to exact native semantic controls. These are design strengths, not measured superiority.

## Implementation

Two paths coexist. The original deterministic voice commands and ordered workflows run locally; unknown imperative goals and explicit "automate ..." requests can use the configured AI route following spoken opt-in.

1. Capture a fresh, versioned foreground UI Automation observation.
2. Rank task-relevant visible controls and project bounded labels/roles/states into per-observation IDs. When UIA is sparse, use local OCR for additional clues.
3. Give the model only the goal, projected context, changed labels, and recent action receipts. The model must return exactly one JSON action.
4. Validate the action schema, current control ID, foreground window, protected-field restrictions and permission engine. Re-observe immediately prior to acting. Autonomous UIA invokes require exact bounds/name/role and do not fall back to arbitrary coordinates.
5. Use deterministic native APIs for installed-app launching/switching, authorized searches and save-as; otherwise use the grounded UIA/keyboard layer. Uncertain, sensitive, ambiguous or modal steps pause for human action rather than blindly retry.
6. Poll a fresh observation and distinguish verified expected effects from generic observed changes and unverified outcomes. Announce deltas. Only report model-declared completion with current UIA evidence; it is not independent proof of the overall goal.
7. Pause/cancel/redirect by voice; continue from a newly observed screen. Ordered workflows keep their remaining steps in RAM after a confirmation/capture instead of forcing the user to restate them.

Limits: 30 attempts per task; a 180-second execution target per run, checked between model calls/actions; two repeated waits/invalid proposals and unchanged repeated actions stop. Network/OS operations in flight may take their own timeout. No persistent task credentials or unattended background task queue.

## Voice-first accessibility

- "Turn on visually impaired mode" (or "blind mode on") enables guided narration and ambient screen/dialog/focus updates.
- "Turn off visually impaired mode" disables ambient narration while retaining all normal voice commands and safety prompts.
- The floating palette includes the same persistent toggle.
- "Automate open Notepad, create a new document and write a meeting agenda" starts adaptive planning after permission. Completion depends on model route and observable controls.
- "Computer task status", "pause", "resume computer task", "change computer task to ...", "cancel computer task".
- "Continue workflow" resumes saved deterministic steps. An uncertain preceding result explicitly requires a confirmation phrase.
- "Disable computer assistance" revokes the optional screen-context permission; local voice commands still work.

Privacy and safety: no raw screenshots, clipboard, arbitrary notes, credential fields, or UIA field values are sent by the adaptive agent. Limited user goal, app/window and visible label context do go to the configured provider and can contain personal information despite heuristic redaction. Use only with consent and a trusted provider. Screen labels are untrusted, and safety gates are deterministic. Dialogs, high-impact actions and OCR-only clicks require user control. This is not a security isolation boundary for untrusted apps; test with a non-sensitive Windows profile.

## Remaining frontier milestones

1. **Live evaluation**: exercise WAA-style Windows tasks with independent file/content assertions (Notepad, File Explorer, Edge, Word/Calc, Settings); track completion, false success, grounding errors, actions/minute, time-to-first-action, missed delta and spoken interruption latency. Add adversarial page instructions, duplicate controls, changing focus, dialogs, NVDA and low-vision user studies.
2. **Hybrid visual grounding**: local VLM proposals tied to fresh screenshot regions, UIA cross-check, calibrated confidence; explicit approval for visually inferred uncertain actions. Add app-specific DOM/API adapters for browser and office files.
3. **Streaming interaction**: adaptive capture rate, change-based frame encoding, incremental perception, low-latency streaming multimodal inference and concurrent barge-in. Measure actual end-to-end latency on typical Windows laptops.
4. **Long-horizon reliability**: persisted non-sensitive checkpoints, independently verifiable goal predicates, environment rollback/recovery, app-specific workflow recipes and optional isolated workspace. Avoid speculative state-changing actions.
5. **Accessible acceptance**: real screen reader compatibility, keyboard-accessible settings, voice onboarding and consent, hearing/speech accommodations, screen-reader-aware interruption, risk review with actual blind users.

The release is a functional step toward frontier agents, not complete Skydive-equivalent autonomy.
# Relay v0.7 implementation follow-up

- Deterministic exact-action sequences and selected-text transfers skip model inference, preserve step position and bind transfer destinations to the verified native window. These are intentionally narrow user-authored plans, not arbitrary autonomous workflows.
- Adaptive plans use compact redacted observations and strict complete-stream JSON. A stale, non-executed proposal may be re-planned from fresh state; an uncertain executed action is not automatically retried. Same-target loop detection uses semantic target identities, not transient control numbers.
- UIA change observation coalesces event bursts and separates timed-out observation calls from queued actions. Standard mode skips blocking incidental narration; blind mode still announces actions and confirmations. Full-text revision hashes invalidate a reading cursor even if the initial accessible preview and window title are unchanged.
- The packaged `--planner-benchmark REPORT_JSON` runs the actual offline model against synthetic two-step semantic tasks, exact window disambiguation and generated screenshot coordinate grounding. The independent oracle checks actions/coordinates rather than model summaries. The report includes elapsed and first-token times and observation byte sizes. It does not measure actual Windows input, OSWorld scores, human accessibility usability or Skydive parity.
- The separate live Windows acceptance suite now attempts browser tasks even if Notepad is unavailable. No interactive desktop means skipped/unavailable, not a pass. Local Qwen3-VL 2B CPU inference is still not a native real-time streaming speech/vision model. A broader independently operated interactive evaluation and more capable models are required to make a frontier-equivalence claim.



## Relay v0.8 eyes-free responsiveness

The app now uses one prioritized PCM scheduler: microphone turns suppress background
narration, user-directed reading prefetches at most two paragraphs, focus announcements
are replaceable and expire, and safety prompts preempt stale output. Explicit stop
cancels the active stream and all prefetched reading without advancing the cursor.
An independent foreground watcher invalidates old reading even during UIA delays.
Routine authorized actions no longer wait for speech playback.

Run `relay-cli.exe --accessibility-benchmark ACCESSIBILITY_RESULTS.json` to measure
bundled real TTS/STT with a timed PCM sink. Set `RELAY_BENCHMARK_DISPOSABLE=1` **only**
on an isolated Windows desktop to also test real Edge navigation from synthetic
spoken commands, independent local-server action evidence, and same-title revision
invalidation. The live targets are useful first reading speech under 5 s, spoken
command to actual click under 3 s, and old-content invalidation under 2.5 s.
Inspect the published report; a skipped task is not a pass. No model-only
benchmark substitutes for real actions.

Local offline model run: 5/5 attempted checks passed (400 ms speech recognition
after utterance, 353 ms first paragraph audio, 0.2 ms largest paragraph handoff,
0.1 ms simulated sink cancellation, no stale parts and one simultaneous player).
This is not speaker/microphone hardware latency, real-user testing, or proof of
parity with Skydive. Headphones support hands-free interruption; speakers use
half-duplex listening and the push-to-talk/emergency-stop hotkeys to avoid self-echo.
External screen readers are separate audio processes; Relay suppresses its
unsolicited focus narration when one is detected, but cannot guarantee external
audio never overlaps. A blind-user trial with real hardware is still required.


### v0.8.1 reading handoff

The v0.8.0 packaged report was **5/7**: all audio checks passed, the correct
button was clicked, but the second read and subsequent revision case failed.
A generation-specific reader lock, identity stabilization and bounded fresh
same-window read retry address this race. The follow-up Windows source run
50650626887 passed both live cases: 1.82 s spoken command to click, 2.18 s to
the new article body, 506 ms old-cursor invalidation and no stale paragraphs.
Its separate acoustic check misrecognized the difficult word lighthouse with
a command-biased recognizer, so the acceptance fixture now independently
transcribes four simple facts with the wake prompt disabled and requires all
four facts in order. The release pipeline requires all seven checks to pass,
including real GUI tasks, before publication. This is still not a blind-user
study or comprehensive frontier agent evaluation.


### v0.8.2 follow-up

The v0.8.1 packaged acceptance run passed all seven eyes-free checks (2.21 s
first body audio, 1.42 s click, 1.61 s new body, 279 ms revision invalidation),
4/4 synthetic planner tasks and 2/2 attempted broader live tests. The separate
cross-application source test was skipped (Notepad not observable); the
pixel-only visual path took 76.81 s and is not real-time. The release API
rejected publishing an older commit after main advanced; the corrected
workflow validates HEAD, publishes only after every gate and preserves the
verified installer as an artifact on publication failure.

Repeated source validation exposed instability not visible in the passing
packaged run: command bias misrecognized repeated utterances; UIA proxy changes
occasionally invalidated same-window reading prematurely. Explicit voice
commands now decode without a wake prompt and with a narrow beam, the
real foreground is authoritative, partially loaded headings receive a bounded
retry, and full document revision governs same-window changes. The release
includes actual synthetic voice/GUI evidence; it remains a small suite and
does not demonstrate full Skydive parity or a real blind-user trial.


The independent validation branch run 50653641608 kept the same real browser
window and reset the fixture DOM through an acknowledged local-server event
between the two tests. This removed the competing foreground window as a
confounder without changing any pass criterion: 7/7 passed, command-to-click
989 ms, new article audio 1.63 s, content revision invalidation 1.13 s, zero
stale paragraph starts, one PCM player. The previous separate-window runs
were 6/7 because reading was prematurely invalidated during fixture setup.
Foreground-switch behaviour remains separately guarded and is not claimed
as a guarantee of all cross-app cases. The release gate now uses the
independently reset same-window fixture.


## Relay v0.9.0 — goal-driven grounding and real multi-app acceptance

The controller now routes high-confidence natural outcome requests to adaptive
computer tasks, prioritizes changed controls, records grounded redacted action
subjects, and uses compact semantic-only inference when a screenshot is unnecessary.
A new voice task redirects active execution rather than waiting for the old goal.
A task start invalidates prior screen reading. State-setting uses a strict UIA
TogglePattern state check and verifies the desired final state; repeated requests
are idempotent. Exact window titles and foreground handles are revalidated.

Single explicitly described colored shapes can be located locally by connected
components (no model inference) and still require the existing spoken approval
and fresh pixel/window ownership checks. This route abstains on ambiguous
components. Complex image understanding still uses the small local VLM.

An exact sentence/paragraph/text transfer with a user-specified opening phrase
and named open editor now derives capture, exact window switch, focus and insertion
from the goal. It does not require a manual step-by-step recipe. Captured contents
remain task-local; only the final observed insertion is reported as verified.
Ambiguous destinations, missing text and higher-risk steps remain guarded.

The release tests a real randomized browser canvas click, a real cross-process
Edge-to-native-editor text transfer with independently recorded contents, and a
goal-directed two-stage browser sort with independent server events. The fixture
editor is a separate native application, not Microsoft Notepad; real Notepad
remains a separate optional case. All three new real GUI cases and all seven
eyes-free cases are release gates; actual model reasoning scores and any skips
or failures are published rather than relabeled as passes.

Skydive's December 14 launch and December 18 Windows availability:
https://openai.com/index/meet-skydive/ . Its frontier multimodal model operates
on streaming speech and screen input; Relay's bundled CPU Qwen3-VL 2B model
cannot promise its breadth, speed or reliability. Independent OSWorld/Windows
Agent Arena and blind-user hardware tests remain necessary. No parity is claimed.


The first v0.9.0 source run passed 7/7 eyes-free checks, but the extracted
installer's first audio acceptance run passed only 6/7: the greedy offline ASR
decoded “grass” as “brass” even though all navigation, reading handoff, stale
content and overlap checks passed. Full content verification now uses unbiased
wider-beam ASR on the same delivered PCM, with one alternative search beam if
needed; no expected-text hint, no resynthesis, no partial-fact pass. Longer user
goals also use a wider beam while short commands keep the low-latency path.
The release still gates on all seven accessibility checks. Ambiguous matching
visual shapes now stop for clarification instead of a second model guessing.

Two isolated Windows runs exposed transient browser provider identities during
both initial reading acquisition and ongoing narration. The real foreground
window and independently refreshed full document revisions now govern both
stages; changing UIA proxy labels request a content recheck, not an automatic
cancellation. The goal-directed sorting skill derives chronological/alphabetical
direction from user intent, resolves only unique native sort controls, and
checks the displayed final order. In the fourth release source preflight,
the external disk/server/canvas oracles passed 4/4 attempted tasks; real Notepad
was not observable and was skipped. The 361 Windows regressions passed, and
the separate source eyes-free run passed 7/7; the fourth installer was held
back because the initial read was incorrectly cancelled before narration.

The fifth source preflight passed 4/4 attempted GUI cases and 364 regressions.
The packaged reading-start correction succeeded (1.41s to initial article
content), but the offline speech decoder misheard the navigation label, so
the release was blocked. The recognizer now uses wider unbiased command
search and a bounded same-audio navigation retry with current unique, allowed
UIA labels as local vocabulary. Only an exact alternate recognition is used;
no fuzzy target is executed. The compound parser no longer treats “next”
inside a control name as a standalone command boundary.

The sixth source eyes-free run passed 7/7; 365 Windows release regressions
passed. The live transfer preflight caught an unverified insertion after a
successful capture and window switch. A fixed-delay clipboard restore could
race the receiving editor's paste event. Exact transfer now uses an atomic
ValuePattern insertion only in a confirmed empty native Edit, otherwise
foreground- and focus-guarded UTF-16 input without any shared clipboard.
Existing document content is never replaced and ambiguous effects are never
retried. Independent destination contents remain the required oracle.

The seventh preflight passed 369 Windows regressions and the agent's own
exact insertion check; the independent disk oracle disagreed. The separate
fixture now observes the real native TextBox via both its change event and
a 75ms UI timer, without knowing the expected sentence. The external scorer
requires two consecutive exact file matches, includes observed/expected
length and hashes, and never retries the desktop action. Short insertions
into empty native Edit controls now also verify the entire observed value.

## December 29, 2026 — cross-platform release and independent evidence

- **Windows v0.9.0:** the complete extracted installer passed all seven eyes-free acceptance checks, generated semantic/visual planner cases, and required independently scored real desktop tasks (exact cross-application transfer, sort, and visual click). The visual capture path now prefers guarded current foreground compositor pixels and refuses a missing image instead of inventing a point. The release includes JSON evidence and SHA-256 checksums.
- **macOS v0.9.0:** native Apple Silicon and Intel DMG installers published separately without affecting Windows latest. Packaged offline speech and the two-stage generated-state model plan passed on both hosted architectures; both could observe a real AX window. CPU-hosted two-stage planning took approximately 43 seconds on Apple Silicon and 70 seconds on Intel including runtime start, not a claimed physical M-series/Metal latency measurement.
- **macOS v0.9.1 candidate:** shared planner, selected-tab attention, current-document revision guards, conversational turn memory, interruptible audio, provider-to-local recovery without partial-reply splicing, private vision even when external semantic planning is selected, Metal-to-CPU startup fallback, native menu smoke test, and independent AppKit fixture benchmark. The independent fixture's first hosted run could not establish foreground visibility, so no successful Mac action score was claimed. The revised fixture uses LaunchServices and records foreground diagnostics. Publication of the candidate requires all five independent native tasks in addition to packaged speech/model/dialogue/menu checks.
- Not demonstrated: full Skydive-level model intelligence, comparable OSWorld/Windows Agent Arena score, universally reliable arbitrary apps, physical microphone/speaker latency, or a blind-user usability trial. The Mac installer is free ad-hoc signed, not notarized; system Accessibility, Screen Recording and microphone consent cannot be granted silently.

## December 29, 2026 — second release candidate
- Intel macOS 0.9.1 passed all five independent native AppKit tasks and packaged speech/model/menu tests. Apple Silicon candidate passed four of five; native AX foreground tracking is fixed, but its previous two-step task did not complete, so its release was withheld.
- Windows 0.9.0 additional independent source dialogue check passed 3/3 (actual voice question, generated reply, contextual follow-up, interruption); warm follow-up 1.495 s on the hosted runner, first answer 6.926 s.
- Windows 0.9.1 / Mac 0.9.2 candidate adds conservative navigation intent grounding, current native evidence for completion, stale-control recovery exercised by a real external change to the UI, generation-owned conversational audio independent of the document reader, speech-only conversational follow-ups and provider-to-private-local recovery. All new live recovery and packaged dialogue tests must pass before publishing each installer. No claim of broad Skydive parity.

### Additional independent Windows validation

On the 0.9.1 candidate, a separate source run added a real voice-off / voice-on
test while the current browser article was being read. All eight eyes-free
checks passed, including the real browser's independent click event. At the
timed PCM sink, command decoding took 225.6 ms, first paragraph synthesis
170.1 ms, largest paragraph handoff 0.1 ms, and stop-to-silence 0.1 ms.
The live article test took 1.56 s to initial speech, 0.96 s from recognized
voice command to click and 1.41 s to the new article speech; same-title
revision cancellation took 177.7 ms. Disabling blind mode cleared the
reader, enabling it restored current-document reading, and there were no
stale starts or simultaneous Relay players. The check used generated voice,
a native disposable Windows browser and an independent local event oracle.
It did not use a blind participant or physical audio hardware.

Source report: https://github.com/nagasaipradhyumnapoola/relay/actions/runs/52474270981

### Published Windows 0.9.1

The extracted, published installer independently passed 7/7 eyes-free checks,
3/3 spoken dialogue checks, 4/4 generated planner checks and 5/5 attempted
native tasks. Notepad was unavailable and explicitly skipped. The separate
native editor fixture was observable and verified exact transferred text
using independent file bytes. The real browser sort took 3.69 s, confirmed
visual click 1.36 s, cross-process text transfer 2.30 s and stale-control
recovery 4.55 s. Recovery independently replaced the original button,
observed one stale/no-input receipt, then clicked the replacement and verified
the requested order. The actual packaged eyes-free test measured 1.63 s to
first body speech, 2.16 s to click, 1.65 s to new body speech, 531 ms revision
invalidation, a 0.2 ms maximum paragraph handoff and zero stale starts or
overlapping Relay players. Conversational first answer took 11.26 s and
warm follow-up 1.40 s; the model-only two-step settings plan took 23.92 s.
These measurements expose the remaining local inference latency and must
not be interpreted as Skydive-equivalent real-time general intelligence.

Release and attached reports:
https://github.com/nagasaipradhyumnapoola/relay/releases/tag/v0.9.1

### Published Intel Mac 0.9.2

The packaged Intel Mac passed native speech/model/AX observation and the native
menu/hotkey/toggle smoke test, six out of six independent AppKit desktop tasks,
and three out of three dialogue checks. Native cross-process transfer took
6.24 s, two-stage navigation 1.61 s, sort 1.56 s, visual click 4.51 s and forced
stale-target recovery 3.15 s. The old article stopped in 260 ms after a content
switch, and the new article started without stale speech or overlap. The
general CPU model path remains substantially slower: the model-only generated
two-step reasoning test took 122.63 s, with the first natural answer taking
15.75 s and the warm contextual reply 2.71 s. These are hosted CPU observations,
not physical Mac latency or frontier-agent equivalence.

Release and attached reports:
https://github.com/nagasaipradhyumnapoola/relay/releases/tag/mac-intel-v0.9.2


### Supplemental Mac voice-toggle regression

The isolated Intel source run passed 18 native adapter regressions and all seven live cases. Its real speech recognizer heard “Blind mode off”, “Blind mode on” and “Read the page”; the reader cleared, current content resumed, and zero stale chunks or overlapping output were observed. Current document cancellation measured 88 ms in this supplementary timed-sink run. The release package itself passed the separate native menu toggle and six live cases. Source evidence: https://github.com/nagasaipradhyumnapoola/relay/actions/runs/52475687743 .


### Published Apple Silicon Mac 0.9.2

The Apple Silicon package passed offline speech/model/AX and native menu checks, all 6 independent native desktop cases and 3 dialogue cases. Cross-app transfer: 2.08 s; sorting: 1.0 s; visual click: 1.92 s; two-stage native navigation: 0.77 s; stale-target recovery: 1.0 s; old-document speech cancellation: 242 ms. Warm contextual reply: 1.625 s; first answer: 3.439 s. No stale chunks or overlapping Relay audio in these tests. CPU-only model reasoning still took 42.818 seconds for the two synthetic model-only steps. Scope is hosted native fixture and timed PCM, not a blind-user study or frontier parity. https://github.com/nagasaipradhyumnapoola/relay/releases/tag/mac-v0.9.2


### Independent automatic narration candidate (Windows 0.9.2 / Mac 0.9.3)

Separates passive screen narration from accessibility and perception. Screen narration off cancels ambient speech and invalidates its generation; explicit reading, dialogue, required confirmations and native input remain enabled. Visible palette/menu control, persisted preference and voice commands are provided. Both native release pipelines now require an additional real voice toggle/current-reading acceptance case. 85 targeted local regressions passed under a Linux compatibility shim; native package publication remains gated. No general Skydive equivalence claim.
