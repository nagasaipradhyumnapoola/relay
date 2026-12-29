"""Context-assisted recognition for explicit UI navigation, never a click API."""
from difflib import SequenceMatcher
import re
from collections import Counter


def key(text):
    return " ".join(re.sub(r"[^a-z0-9]+"," ",str(text or "").casefold()).split())


def click_target(text):
    cleaned=key(text)
    m=re.fullmatch(r"(?:click|tap) (?:on )?(?:the )?(.+)",cleaned)
    if not m:
        return None
    target=m.group(1)
    if re.search(r"\b(?:and|then|after|not|never|instead|or|click|tap|open|send|delete|buy|install|submit|confirm)\b",target):
        return None
    return target if 1<=len(target.split())<=6 else None


def nearby_labels(target,labels):
    target=key(target)
    counts=Counter(key(label) for label in labels)
    if counts[target]:
        return ()  # original acoustic target already observed
    result=[]
    for label in labels:
        normalized=key(label)
        # Never infer a control from a wholly different first word. For
        # multiword labels, use the remaining audio as an additional cue.
        if (not normalized or counts[normalized]!=1 or len(label)>80
                or not re.fullmatch(r"[A-Za-z0-9 _.,:()/-]+",label)
                or normalized.split()[0]!=target.split()[0]
                or len(normalized.split())<2):
            continue
        if SequenceMatcher(None,target,normalized).ratio()>=.67:
            result.append(label)
    return tuple(result[:8])


def exact_retry(original,alternate,labels):
    target=click_target(alternate)
    if not target or not click_target(original):
        return original
    matches=[label for label in labels if key(label)==target]
    # Require the new independently decoded words to literally match a
    # unique label, not just the fuzzy similarity that requested a retry.
    return "click "+matches[0] if len(matches)==1 else original


def narration_retry_direction(text):
    """A narrow retry trigger for a likely misheard narration setting, not a command."""
    from relay.intent import Kind, parse
    if parse(text).kind == Kind.AUTO_NARRATION:
        return None
    match=re.fullmatch(r"screen ([a-z]+(?: [a-z]+){0,2}) (on|off)",key(text))
    if not match:
        return None
    words,direction=match.groups()
    # Preserve other legitimate screen settings. Unknown short phonetic
    # variants such as "the ratio" can request a second decoder pass, but
    # they never execute an action without an exact alternate transcript.
    if set(words.split()) & {"rotation","orientation","recording","sharing","reader","protection","vibration","lock","brightness","timeout","mirroring","display","privacy","record","share"}:
        return None
    return direction


def exact_narration_retry(alternate,direction):
    """Accept only a literal parsed setting and the independently heard direction."""
    from relay.intent import Kind, parse
    intent=parse(alternate)
    return alternate if intent.kind==Kind.AUTO_NARRATION and intent.get("state")==direction else None
