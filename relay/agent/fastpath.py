"""Deterministic routing for explicit, unambiguous instructions.

Only parse a complete user-authored sequence. Never derive steps from UI text
or model output. Every step must still pass the normal fresh-target executor
and the same permission checks. Unknown or ambiguous requests use the planner.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ExplicitStep:
    action: str
    argument: str


# Quotes are required for literal text: a phrase such as "type the answer"
# is a reasoning request, not permission to literally type those words.
_KEYS = {"tab", "shift+tab", "up", "down", "left", "right", "pageup",
         "pagedown", "home", "end", "esc", "ctrl+f", "ctrl+l", "ctrl+t", "ctrl+n"}
_QUOTED = re.compile(r'^type\s+"([^"\r\n]{1,1500})"$', re.I)
_LABEL = re.compile(r"^(click|open|switch to)\s+([\w .()'-]{1,100})$", re.I)
_COMPLEX = re.compile(r"\b(?:and|or|until|unless|after|before|which|where|when|then|first|last|all|any)\b", re.I)
_TRANSFER = re.compile(r"^copy\s+(?:the\s+)?selected text\s+(?:into|to)\s+(?:the\s+)?open\s+(notepad|word|wordpad|excel|libreoffice writer|libreoffice calc|textedit|pages)(?:\s+window)?[.]?$",re.I)
_TOGGLE = re.compile(r"^(?:turn|switch) (on|off) (?:the )?([\w .()'-]{1,100})$",re.I)
_WINDOW = re.compile(r'^switch to (?:the )?(?:open )?window (?:titled|named|called)\s+["\']?([^"\'\r\n]{1,150}?)["\']?[.!]?$', re.I)
_EDITORS={"notepad":{"notepad.exe"},"word":{"winword.exe","com.microsoft.word"},"wordpad":{"wordpad.exe"},
          "excel":{"excel.exe","com.microsoft.excel"},"libreoffice writer":{"soffice.exe","soffice.bin"},
          "libreoffice calc":{"soffice.exe","soffice.bin","org.libreoffice.script"},"textedit":{"com.apple.textedit"},"pages":{"com.apple.iwork.pages"}}


def compile_steps(goal: str) -> tuple[ExplicitStep, ...]:
    """Return an entire exact sequence, or no plan. Quoted THEN is literal."""
    # Explicit visual color/shape requests must use visual grounding rather
    # than being mistaken for a literal UIA label.
    from relay.perception.visual_grounding import direct_target
    if direct_target(goal):
        return ()
    transfer=_TRANSFER.fullmatch(goal.strip())
    if transfer:
        app=transfer[1].lower()
        return (ExplicitStep("capture_selection","selection"),
                ExplicitStep("switch_editor",app),ExplicitStep("insert_selection",app))
    clauses = re.split(r'\s*,?\s+then\s+(?=(?:[^"]*"[^"]*")*[^"]*$)', goal.strip(), flags=re.I)
    if not 1 <= len(clauses) <= 12:
        return ()
    steps = []
    for clause in clauses:
        clause = clause.strip()
        win=_WINDOW.fullmatch(clause)
        if win:
            steps.append(ExplicitStep("switch_title",win[1].strip()))
            continue
        toggle=_TOGGLE.fullmatch(clause)
        if toggle and not _COMPLEX.search(toggle[2]):
            steps.append(ExplicitStep("toggle_"+toggle[1].lower(),toggle[2].strip()))
            continue
        m = _QUOTED.fullmatch(clause)
        if m:
            steps.append(ExplicitStep("type", m[1]))
            continue
        m = _LABEL.fullmatch(clause)
        if m and not _COMPLEX.search(m[2]) and not m[2].lower().startswith("the "):
            steps.append(ExplicitStep({"switch to":"switch"}.get(m[1].lower(), m[1].lower()), m[2].strip()))
            continue
        if clause.lower() in ("scroll up", "scroll down"):
            steps.append(ExplicitStep("scroll", clause.lower().split()[1]))
            continue
        if clause.lower().startswith("press ") and clause[6:].lower() in _KEYS:
            steps.append(ExplicitStep("key", clause[6:].lower()))
            continue
        return ()
    return tuple(steps)


def ground(step: ExplicitStep, frame, workspace=None, destination=None):
    """Return one exact observable action; never guess or match a substring."""
    if step.action in ("toggle_on","toggle_off"):
        hits=[(k,e) for k,e in frame.controls.items()
              if e.provenance=="uia" and e.name.casefold().strip()==step.argument.casefold()
              and type(e.states.get("toggled")) is bool]
        return {"action":"set_toggle","target":hits[0][0],"state":step.action[7:]} if len(hits)==1 else None
    if step.action == "click":
        hits = [(k, e) for k, e in frame.controls.items()
                if e.provenance == "uia" and e.name.casefold().strip() == step.argument.casefold()
                and (e.role in {"Button","Hyperlink","MenuItem","ListItem","TabItem","CheckBox",
                               "RadioButton","TreeItem","SplitButton","ComboBox","Edit"}
                     or set(e.actions).intersection({"invoke","toggle","select","expand"}))]
        return {"action":"click","target":hits[0][0]} if len(hits) == 1 else None
    if step.action == "capture_selection":
        return {"action":"capture","target":"selection","slot":"selected_text"} if frame.snapshot.selection else None
    if step.action == "switch_editor":
        cap=workspace.captures.get("selected_text") if workspace else None
        if not cap:
            return None
        hits=[(k,w) for k,w in frame.windows.items()
              if w.app.casefold() in _EDITORS[step.argument] and (w.app,w.title)!=(cap.source,cap.title)]
        return {"action":"switch_window","window":hits[0][0]} if len(hits)==1 else None
    if step.action in ("type","insert_selection"):
        f = frame.snapshot.focus
        hits = [k for k,e in frame.controls.items() if f and e == f and e.provenance == "uia"
                and e.role in {"Edit","Document","ComboBox","TextBox"} and not e.states.get("readonly")]
        if len(hits)!=1:
            return None
        if step.action=="insert_selection":
            cap=workspace.captures.get("selected_text") if workspace else None
            scope=(frame.snapshot.foreground_hwnd,frame.snapshot.foreground_app,frame.snapshot.foreground_title)
            if not cap or scope!=destination or frame.snapshot.foreground_app.casefold() not in _EDITORS[step.argument] or (frame.snapshot.foreground_app,frame.snapshot.foreground_title)==(cap.source,cap.title):
                return None
            return {"action":"insert_capture","target":hits[0],"slot":"selected_text"}
        return {"action":"type","target":hits[0],"text":step.argument}
    if step.action in ("open","switch","switch_title"):
        names = [n for n in frame.apps if n.casefold() == step.argument.casefold()]
        if step.action in ("switch","switch_title"):
            windows = [(k,w) for k,w in frame.windows.items()
                       if w.title.casefold() == step.argument.casefold()]
            if len(windows) == 1:
                return {"action":"switch_window","window":windows[0][0]}
            if len(windows) > 1:
                return None
            if step.action=="switch_title":
                return None
        return {"action":step.action,"app":names[0]} if len(names) == 1 else None
    if step.action in ("scroll","key"):
        return {"action":step.action, "direction" if step.action == "scroll" else "key":step.argument}
    return None
