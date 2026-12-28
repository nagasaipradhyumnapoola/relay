"""Ground an explicitly requested exact text transfer to an observable local editor.

The user names the desired content by its opening words and names the destination
editor. The controller derives capture -> locate window -> focus -> insert from the
goal; it does not require the user to enumerate mouse clicks. For ambiguous content
or complex goals, the adaptive planner remains available. Captures stay in RAM.
"""
from __future__ import annotations
from dataclasses import dataclass
import re

_PREFIX = re.compile(
    r"^(?:please\s+)?(?:copy|transfer)\s+(?:the\s+)?(?:exact\s+)?"
    r"(sentence|paragraph|text)\s+(?:beginning|starting)\s+(?:with\s+)?"
    r'(?:"([^"\n]{1,80})"|([^\n]{1,80}?))'
    r"(?:\s+from\s+(?:the\s+)?(?:current|active|this|visible)\s+(?:page|screen|window|document))?"
    r"\s+(?:into|to)\s+(?:the\s+)?(?:open|existing)\s+(.+?)[.!]?$",re.I)
_FILE = re.compile(r"(?<![\w.])[\w-]+\.(?:txt|md|csv|docx?|xlsx?|odt|ods)\b",re.I)
_EDITABLE={"Edit","Document","TextBox","ComboBox"}


@dataclass(frozen=True)
class TransferGoal:
    kind: str
    prefix: str
    destination: str
    apps: frozenset[str]


def parse_transfer(goal, editor_aliases):
    m=_PREFIX.fullmatch(goal.strip())
    if not m:
        return None
    dest=m[4].strip()
    prefix=(m[2] or m[3]).strip()
    # A single transfer, not a guessed interpretation of a larger goal.
    if re.search(r"\b(?:then|and|or|unless|until|save|send|delete|summari[sz]e|format|replace|publish)\b",dest,re.I):
        return None
    if re.search(r"\b(?:then|into|to|from|and then)\b",prefix,re.I) and not m[2]:
        return None
    apps=frozenset(app for app,aliases in editor_aliases.items()
                   if any(re.search(r"\b"+re.escape(name)+r"\b",dest,re.I) for name in aliases))
    if not apps or not prefix:
        return None
    return TransferGoal(m[1].lower(),prefix,dest,apps)


def extract_match(text: str, intent: TransferGoal) -> str | None:
    """Find one complete user-anchored item in fresh readable document content."""
    if not isinstance(text,str) or not text.strip():
        return None
    if intent.kind=="sentence":
        # Keep complete sentences only, split also at accessible paragraph
        # boundaries (headings and paragraphs can share a Document control).
        items=re.split(r"(?<=[.!?])\s+|[\r\n]+",text)
        items=[v.strip() for v in items if re.search(r"[.!?]$",v.strip())]
    elif intent.kind=="paragraph":
        items=[v.strip() for v in re.split(r"\r?\n\s*\r?\n|[\r\n]+",text)]
    else:
        items=[v.strip() for v in re.split(r"[\r\n]+",text)]
    hits=list(dict.fromkeys(v for v in items if v.casefold().startswith(intent.prefix.casefold()) and len(v)<=1500))
    return hits[0] if len(hits)==1 else None


def action_for(intent, frame, workspace, receipts):
    """Ground the next step, with exact destination identity and no UI guesses."""
    snap=frame.snapshot
    if snap.dialogs:
        return None
    if any(r.action=="insert_capture" and r.state=="verified" for r in receipts):
        # Completion is governed by the prior actual insertion check and remains
        # bound to the verified destination; never claim a changed window is it.
        return {"action":"done","evidence":[]} if workspace.captures.get("exact_text") else None
    capture=workspace.captures.get("exact_text")
    if not capture:
        hits=[]
        for cid,e in frame.controls.items():
            value=(e.value or e.name).strip()
            if e.provenance!="uia" or e.role not in ("Text","Document","ListItem","DataItem") or not value.casefold().startswith(intent.prefix.casefold()):
                continue
            # A sentence must be one complete displayed item. Don't silently copy
            # several sentences, or a document with only a matching preview.
            if intent.kind=="sentence" and (not re.search(r"[.!?]$",value) or re.search(r"[.!?]\s+\w",value)):
                continue
            if len(value)>1500:
                continue
            hits.append(cid)
        if len(hits)==1:
            return {"action":"capture","target":hits[0],"slot":"exact_text"}
        if not hits and snap.uia_available and any(e.role=="Document" for e in snap.elements):
            # Some applications expose all content in one document rather than
            # individual paragraph controls. The executor independently extracts
            # the requested item from fresh document text, never its preview.
            return {"action":"capture","target":"document","slot":"exact_text"}
        return None
    candidates=[(k,w) for k,w in frame.windows.items()
                if w.app.casefold() in intent.apps and (w.app,w.title)!=(capture.source,capture.title)]
    filenames=_FILE.findall(intent.destination)
    if filenames:
        candidates=[(k,w) for k,w in candidates if any(re.search(
            r"(?<![\w.])"+re.escape(name)+r"(?![\w.])",w.title,re.I) for name in filenames)]
    elif len(candidates)>1:
        candidates=[(k,w) for k,w in candidates if w.title.casefold() in intent.destination.casefold()]
    if len(candidates)!=1:
        return None
    wid,window=candidates[0]
    if (snap.foreground_hwnd,snap.foreground_app,snap.foreground_title)!=(window.hwnd,window.app,window.title):
        return {"action":"switch_window","window":wid}
    editors=[(k,e) for k,e in frame.controls.items() if e.provenance=="uia"
             and e.role in _EDITABLE and not e.states.get("readonly")]
    focused=[k for k,e in editors if snap.focus and e==snap.focus]
    if len(focused)==1:
        return {"action":"insert_capture","target":focused[0],"slot":"exact_text"}
    if not focused and len(editors)==1:
        return {"action":"click","target":editors[0][0]}
    return None
