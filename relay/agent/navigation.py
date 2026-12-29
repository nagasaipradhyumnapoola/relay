"""Conservative goal-directed semantic navigation.

A navigation outcome can be resolved without an LLM when the user's words
uniquely match actual native navigation controls. A category may cover only a
subset of the requested target; completion requires current visible evidence.
No inferred clicks for edits, switches, destructive actions or complex goals.
"""
from __future__ import annotations
import re

_GENERIC={"the","a","an","my","this","current","app","application","window",
          "page","screen","settings","preferences","options","option","panel",
          "section","menu","tab","controls","control","view","dialog","area",
          "for","of","in","on","to","me","please"}
_ACTIONABLE={"Button","Hyperlink","MenuItem","TabItem","TreeItem","ListItem"}
_EVIDENCE={"Text","Static","StatusBar","Document","Group","Heading"}
_UNSAFE=re.compile(r"\b(?:delete|remove|erase|reset|disable|enable|turn|set|change|edit|buy|purchase|send|submit|publish|share|install|uninstall|password|security|payment|account|credential|confirm|execute|run|close|quit|cancel|sign|log|export|save|download)\b")
_COMPLEX=re.compile(r"\b(?:and|then|after|before|except|without|not|never|don't|do not|or|while)\b")
_PREFIX=re.compile(r"^(?:please\s+)?(?:show(?:\s+me)?|navigate\s+to|go\s+to|take\s+me\s+to|open|find)\s+(.+)$")
_NOT_READY=re.compile(r"\b(?:not|unavailable|failed|error|loading|disabled|denied|no)\b")

def words(text):
    return set(re.findall(r"[a-z0-9]+",text.casefold()))-_GENERIC

def intent(goal):
    g=" ".join(goal.casefold().strip(" .!?").split())
    m=_PREFIX.fullmatch(g)
    if not m or _COMPLEX.search(g) or _UNSAFE.search(g):return None
    target=m[1]
    # Restrict to explicitly navigational outcomes, not a search for arbitrary
    # text or an application launch ("open Calculator").
    if not re.search(r"\b(?:settings|preferences|options|panel|section|menu|tab|controls|page|view)\b",target):return None
    tokens=words(target)
    return frozenset(tokens) if 1<=len(tokens)<=7 else None

def _native(el):
    return el.provenance=="uia" and not el.states.get("offscreen") and el.states.get("enabled") is not False

def evidence(target,frame,receipts):
    if not target:return []
    done=[r for r in receipts if r.action=="click" and r.state in ("observed","verified")
          and target.issubset(words(r.subject))]
    hits=[]
    for cid,e in frame.controls.items():
        label=e.name.casefold()
        if not _native(e) or _NOT_READY.search(label) or not target.issubset(words(label)):continue
        if e.states.get("selected") and e.role in ("TabItem","TreeItem","ListItem"):
            hits.append(cid)
        elif done and e.role in _EVIDENCE:
            # A separately observed heading/status, after the actual named
            # control was activated, is stronger than a model's done assertion.
            hits.append(cid)
    return hits[:4]

def action_for(goal,frame,receipts):
    target=intent(goal)
    if not target or frame.snapshot.dialogs:return None
    verified=evidence(target,frame,receipts)
    if verified:return {"action":"done","evidence":verified}
    successful={r.subject.casefold() for r in receipts if r.action=="click" and r.state in ("observed","verified")}
    candidates=[]
    for cid,e in frame.controls.items():
        label=e.name.casefold()
        if (not _native(e) or e.role not in _ACTIONABLE or e.states.get("toggled") is not None
            or e.states.get("selected") or label in successful or _UNSAFE.search(label)):continue
        terms=words(label)
        if terms and terms.issubset(target):
            candidates.append((len(terms),cid))
    if not candidates:return None
    best=max(n for n,_ in candidates)
    matches=[cid for n,cid in candidates if n==best]
    if len(matches)!=1:return None
    # A stale target receipt is explicitly not an input attempt. Re-observe
    # and use the newly identified target without duplicating a real mutation.
    return {"action":"click","target":matches[0]}
