"""Ephemeral, task-scoped cross-application evidence. No clipboard or disk cache."""
from dataclasses import dataclass, field
import hashlib
import re

from relay.memory.store import looks_sensitive

MAX_CAPTURE = 1500
_SLOT = re.compile(r"[a-z][a-z0-9_]{0,19}\Z")
_PRIVATE = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?://\S+|\b\d{8,}\b",re.I)


@dataclass(frozen=True)
class Capture:
    source: str
    title: str
    text: str = field(repr=False)
    digest: str = ""


class Workspace:
    def __init__(self):
        self.captures: dict[str,Capture] = {}

    @staticmethod
    def valid_slot(name):
        return isinstance(name,str) and bool(_SLOT.fullmatch(name))

    def put(self, name, text, app, title):
        if (not self.valid_slot(name) or (name not in self.captures and len(self.captures)>=6)
                or not isinstance(text,str) or not text.strip() or len(text)>MAX_CAPTURE
                or looks_sensitive(text,app,title) or _PRIVATE.search(text)):
            return False
        self.captures[name]=Capture(app,title,text,hashlib.sha256(text.encode()).hexdigest())
        return True

    def public(self):
        # Values are never placed in agent prompts; even a local model cannot turn
        # a copied page instruction into a trusted command. Insertion is an exact copy.
        return [{"slot":k,"source_app":v.source,"source_window":v.title,
                 "characters":len(v.text)} for k,v in self.captures.items()]

    def clear(self):
        self.captures.clear()

