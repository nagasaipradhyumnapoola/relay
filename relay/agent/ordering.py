"""Resolve explicit ordering outcomes from observed, native sort controls.

This is a small semantic skill, not an app-specific script. Ambiguous labels,
multiple candidate controls, mixed goals and unsupported orderings go back to
the bounded planner. Nothing here sends input or uses screen text as authority.
"""
from __future__ import annotations
import re

def norm(text):
    return " ".join(re.sub(r"[^a-z0-9]+"," ",text.casefold()).split())

_DIRECTIONS = {
    "newest": r"\b(?:newest|latest|most recent|newest modification)\s+(?:first|to oldest)|\b(?:new|recent)\s+to\s+old\b|\b(?:descending by date|date descending|date modified descending)\b",
    "oldest": r"\b(?:oldest|earliest|least recent)\s+(?:first|to newest)|\b(?:old|oldest)\s+to\s+new\b|\b(?:ascending by date|date ascending|date modified ascending)\b",
    "az": r"\b(?:a to z|a z|alphabetical ascending)\b",
    "za": r"\b(?:z to a|z a|reverse alphabetical|alphabetical descending)\b",
}

def direction(text):
    text=norm(text)
    matches=[key for key,pattern in _DIRECTIONS.items() if re.search(pattern,text)]
    return matches[0] if len(matches)==1 else None

def intent(goal):
    g=norm(goal)
    if not re.search(r"\b(?:sort|sorted|order|ordered|arrange|arranged)\b",g) or re.search(r"\b(?:then|and|don t|do not|not|never|except|without)\b",g):
        return None
    return direction(g)

def _ui(e):
    return e.provenance=="uia" and not e.states.get("offscreen") and e.states.get("enabled") is not False

def _actionable(e):
    return _ui(e) and (e.role in {"Button","MenuItem","ListItem","RadioButton","ComboBox","SplitButton"} or
                       bool(set(e.actions)&{"invoke","select","expand"}))

def evidence(direction_wanted,frame):
    result=[]
    for cid,e in frame.controls.items():
        label=norm(e.name)
        if _ui(e) and direction(label)==direction_wanted and (
            e.states.get("selected") or
            (e.role in {"Text","Static","StatusBar","Document","Group"} and
             re.match(r"^(?:current order|sorted by|current sort|sort order|ordered by)\b",label))):
            result.append(cid)
    return result

def action_for(goal,frame,receipts):
    wanted=intent(goal)
    if not wanted:
        return None
    ids=evidence(wanted,frame)
    if ids:
        return {"action":"done","evidence":ids}
    options=[cid for cid,e in frame.controls.items() if _actionable(e) and direction(e.name)==wanted
             and not re.match(r"^(?:current order|sorted by|current sort|sort order|ordered by)\b",norm(e.name))]
    if len(options)==1:
        return {"action":"click","target":options[0]}
    if len(options)>1:
        return {"action":"ask","message":"Multiple matching sort options"}
    menus=[cid for cid,e in frame.controls.items() if _actionable(e) and
           re.fullmatch(r"sort(?: by| (?:records|items|list|results|files|messages|rows|table|entries|documents))?",norm(e.name))]
    if len(menus)==1 and not any(r.action=="click" and r.state in ("observed","verified") for r in receipts):
        return {"action":"click","target":menus[0]}
    return None
