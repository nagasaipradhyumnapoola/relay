"""Identify the active document without reading background tabs or noisy chrome."""
from __future__ import annotations
import hashlib
from dataclasses import dataclass
from relay.perception.semantic import ScreenSnapshot
from relay.safety import is_protected_field


def content_revision(text):
    """Hash full normalized readable text, not just the UIA preview."""
    return hashlib.sha256(" ".join((text or "").split()).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Attention:
    scope: tuple
    tabs: tuple
    document: tuple


def identity(snap):
    if not isinstance(snap,ScreenSnapshot) or not snap.foreground_app or not snap.foreground_title:
        return None
    def visible(e):
        return (not e.states.get("offscreen") and e.bbox[2]>e.bbox[0] and e.bbox[3]>e.bbox[1]
                and not e.states.get("protected") and not e.states.get("is_password")
                and not is_protected_field(e.role,e.name))
    tabs=tuple(sorted((e.name,e.stable_id) for e in snap.elements if e.role=="TabItem" and
                      e.states.get("selected") and visible(e)))
    docs=[e for e in snap.elements if e.role=="Document" and visible(e)]
    if snap.focus and snap.focus.role=="Document" and visible(snap.focus):
        # Choosing the focus proxy when exactly one real document is present
        # causes identity churn merely from a focus change.
        if not docs:
            docs=[snap.focus]
        elif len(docs)>1:
            matched=[e for e in docs if e.stable_id and e.stable_id==snap.focus.stable_id]
            if len(matched)==1:
                docs=matched
    # Prefer the visible named/document-content identity; do not key on geometry
    # because a resize or scroll is not a different document. Values are hashed,
    # never kept for later speech or diagnostic output.
    signatures=tuple(sorted({(e.name or (e.stable_id if not e.value else ""),e.name,hashlib.sha256(e.value.encode()).hexdigest())
                             for e in docs if e.name or e.value or e.stable_id}))
    return Attention((snap.foreground_hwnd,snap.foreground_app,snap.foreground_title),tabs,signatures)


def changed(before,after):
    if before is None or after is None:
        return False  # unavailable identity is handled separately by window guard
    if before.scope!=after.scope or before.tabs!=after.tabs:
        return True
    # Do not cancel merely because the accessibility provider briefly omits a
    # document; do cancel if it exposes a different document/content revision.
    return bool(before.document and after.document and before.document!=after.document)
