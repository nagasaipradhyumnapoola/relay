"""Distinguish conversational questions from requests to operate the desktop."""
import re

_ASK_ACTION=re.compile(r"^(?:please\s+)?(?:can|could|would|will) you\s+(?:please\s+)?(?:open|click|press|switch|find|type|search|read|make|create|send|navigate|show|copy|paste|sort|save|close|download|move|rename|launch|start)\b",re.I)
_QUESTION=re.compile(r"^(?:please\s+)?(?:what|who|why|when|where|which|how|explain|tell me|describe why|help me understand|do you know|is it|are there|what about|and what|and why|can you explain|could you explain|would you explain|hello|hi|hey)\b",re.I)

def is_dialogue(text,kind):
    from relay.intent import Kind
    if kind in (Kind.CALCULATE,):return True
    if kind not in (Kind.ASK,Kind.UNKNOWN):return False
    if _ASK_ACTION.match(text) and not re.match(r"^(?:can|could|would|will) you (?:please )?show me how\b",text,re.I):
        return False
    return kind==Kind.ASK or bool(_QUESTION.match(text))
