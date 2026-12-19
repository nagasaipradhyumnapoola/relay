"""Reading content through UI Automation: documents, web pages, links, headings.

Runs ON the UIA worker thread (call through ``UIAWorker.run``). Uses native UIA
searches (IUIAutomationElement.FindAll) rather than walking the tree in Python — a
web page is thousands of nodes and 20-40 levels deep, and a native search finds its
617 links in about a third of a second where a Python walk takes six. Text comes from
the TextPattern of the visible document (a web page, Word, Notepad), which reads a
whole page in well under a second. Nothing here clicks or types.
"""

from __future__ import annotations

from dataclasses import dataclass

TS_DESCENDANTS = 4
TS_SUBTREE = 7
IGNORE_CASE = 1
MAX_TEXT = 60000


def _ua():
    from uiautomation.uiautomation import _AutomationClient

    return _AutomationClient.instance().IUIAutomation


def _fg():
    import uiautomation as auto

    # Never fall back to the desktop root: it includes closed/other applications.
    return auto.GetForegroundControl()


def _find_all(elem, prop, value, scope=TS_DESCENDANTS):
    ua = _ua()
    arr = elem.FindAll(scope, ua.CreatePropertyCondition(prop, value))
    return [arr.GetElement(i) for i in range(arr.Length)]


def _area(e) -> int:
    try:
        r = e.CurrentBoundingRectangle
        return max(0, r.right - r.left) * max(0, r.bottom - r.top)
    except Exception:
        return 0


def _bbox(e) -> tuple[int, int, int, int]:
    try:
        r = e.CurrentBoundingRectangle
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        return (0, 0, 0, 0)


def active_document():
    """Select the active, visible document only, not merely the largest stale tab."""
    import uiautomation as auto
    fg = _fg()
    if fg is None:
        return None
    title = (getattr(fg, "Name", "") or "").casefold()
    docs = []
    for e in _find_all(fg.Element, auto.PropertyId.ControlTypeProperty, auto.ControlType.DocumentControl):
        try:
            if not e.CurrentIsOffscreen and _area(e) > 0 and not e.CurrentIsPassword:
                docs.append(e)
        except Exception:
            continue
    if docs:
        # Chromium may expose inactive documents with stale nonzero bounds. Prefer
        # the document whose accessible name matches the foreground window title.
        matching = [e for e in docs if (name := (e.CurrentName or "").strip().casefold()) and name in title]
        try:
            focus = auto.GetFocusedControl()
            node = focus
            for _ in range(20):
                if node is None:
                    break
                if node.ControlTypeName == "DocumentControl":
                    element = node.Element
                    for candidate in docs:
                        if _ua().CompareElements(candidate, element):
                            return candidate
                    break
                node = node.GetParentControl()
        except Exception:
            pass
        if len(matching)==1:
            return matching[0]
        return docs[0] if len(docs) == 1 else None
    # Native editors may expose Edit instead of Document. Do not use omnibox text.
    if _is_browser(fg):
        return None
    edits = []
    for e in _find_all(fg.Element, auto.PropertyId.ControlTypeProperty, auto.ControlType.EditControl):
        try:
            if not e.CurrentIsOffscreen and not e.CurrentIsPassword and _area(e) > 0:
                edits.append(e)
        except Exception:
            continue
    try:
        focus=auto.GetFocusedControl()
        if focus is not None:
            for candidate in edits:
                if _ua().CompareElements(candidate,focus.Element):
                    return candidate
    except Exception:
        pass
    return edits[0] if len(edits)==1 else None


def _is_browser(fg):
    title = (getattr(fg, "Name", "") or "").lower()
    cls = (getattr(fg, "ClassName", "") or "").lower()
    return "chrome_widgetwin" in cls or any(x in title for x in (" - google chrome", " - microsoft edge", " - brave", " - mozilla firefox", " - opera"))


def _visible_root():
    doc = active_document()
    if doc is not None:
        return doc
    fg = _fg()
    return fg.Element if fg is not None and not _is_browser(fg) else None


def _text_of(elem, max_chars: int) -> str:
    import uiautomation as auto

    try:
        ctrl = auto.Control.CreateControlFromElement(elem)
        tp = ctrl.GetTextPattern()
        if tp is not None:
            txt = (tp.DocumentRange.GetText(max_chars) or "").strip()
            if txt:
                return txt
        vp = ctrl.GetValuePattern()
        if vp is not None:
            txt = (vp.Value or "").strip()
            if txt:
                return txt[:max_chars]
    except Exception:
        pass
    return ""


def document_text(max_chars: int = MAX_TEXT) -> tuple[str, str]:
    """(title, text) of what the user is reading: the visible document's full text,
    else the focused text control, else the focused field's value."""
    import uiautomation as auto

    from relay.safety import is_protected_field

    fg = _fg()
    title = ""
    try:
        title = (fg.Name or "").strip() if fg is not None else ""
    except Exception:
        pass
    doc = active_document()
    if doc is not None:
        text = _text_of(doc, max_chars)
        if text:
            return title, text
    if fg is None or _is_browser(fg):
        return title, ""
    try:
        fc = auto.GetFocusedControl()
        if fc is not None:
            role = (fc.ControlTypeName or "").replace("Control", "")
            if is_protected_field(role=role, name=fc.Name or ""):
                return title, ""
            tp = fc.GetTextPattern()
            if tp is not None:
                text = (tp.DocumentRange.GetText(max_chars) or "").strip()
                if text:
                    return title, text
            vp = fc.GetValuePattern()
            if vp is not None and (vp.Value or "").strip():
                return title, vp.Value.strip()[:max_chars]
    except Exception:
        pass
    return title, ""


_HEADER_CHROME = {
    "minimize", "maximize", "restore", "close", "system", "system menu bar",
    "application", "title bar", "restore down", "minimise", "maximise",
    "back", "forward", "reload", "refresh", "home", "address and search bar",
    "search or enter web address", "address bar", "new tab", "tab", "close tab",
    "app bar", "navigation", "navigation bar", "nav bar", "menu bar", "extensions", "downloads",
    "settings and more", "customize and control", "skip to main content",
    "accept cookies", "accept all", "reject all", "cookie settings",
}


def visible_text(max_items: int = 300) -> str:
    """Fallback reading for apps without a document: the names of the visible text
    labels in tree (reading) order, de-duplicated and filtered of header chrome."""
    import uiautomation as auto

    root = _visible_root()
    if root is None:
        return ""
    out: list[str] = []
    seen: set[str] = set()
    for e in _find_all(
        root, auto.PropertyId.ControlTypeProperty, auto.ControlType.TextControl
    )[: max_items * 2]:
        try:
            if e.CurrentIsOffscreen:
                continue
            name = (e.CurrentName or "").strip()
        except Exception:
            continue
        low = name.lower()
        if low in _HEADER_CHROME or any(low.startswith(c) for c in ("minimize", "maximize", "close tab")):
            continue
        if name and name not in seen:
            seen.add(name)
            out.append(name)
        if len(out) >= max_items:
            break
    return "\n".join(out)


def clean_content_text(query: str = "", max_chars: int = MAX_TEXT) -> tuple[str, str]:
    """Extract primary content text, stripping header, navbar, and cookie boilerplate.
    If query is provided, prioritizes paragraphs answering or matching the query (Perplexity style).
    """
    title, text = document_text(max_chars=max_chars)
    if not text:
        text = visible_text(max_items=200)
    if not text:
        return title, ""

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Filter leading header/nav lines
    cleaned_lines = []
    for ln in lines:
        low = ln.lower()
        if (
            low in _HEADER_CHROME
            or (len(low)<100 and any(low.startswith(c) for c in ("cookie settings", "cookie policy", "terms of service", "privacy policy", "accept all cookies", "navigation bar", "nav bar", "skip to", "manage cookies")))
        ):
            continue
        cleaned_lines.append(ln)

    if not query:
        return title, "\n".join(cleaned_lines)

    # Contextual query matching: score paragraphs
    q_words = [w for w in query.lower().split() if len(w) > 2]
    if not q_words:
        return title, "\n".join(cleaned_lines)

    matched = []
    rest = []
    for ln in cleaned_lines:
        low = ln.lower()
        score = sum(1 for w in q_words if w in low)
        if score > 0:
            matched.append((score, ln))
        else:
            rest.append(ln)

    matched.sort(key=lambda x: x[0], reverse=True)
    ordered = [ln for _, ln in matched] + rest
    return title, "\n".join(ordered)


@dataclass(frozen=True)
class Item:
    name: str
    role: str  # "link" | "heading" | "button" | ...
    bbox: tuple[int, int, int, int]
    level: int = 0  # heading level when known


def links(limit: int = 400) -> list[Item]:
    import uiautomation as auto

    root = _visible_root()
    if root is None:
        return []
    out: list[Item] = []
    for e in _find_all(
        root, auto.PropertyId.ControlTypeProperty, auto.ControlType.HyperlinkControl
    ):
        try:
            name = " ".join((e.CurrentName or "").split())
        except Exception:
            continue
        if name:
            out.append(Item(name, "link", _bbox(e)))
        if len(out) >= limit:
            break
    return out


def headings(limit: int = 200) -> list[Item]:
    import uiautomation as auto

    root = _visible_root()
    if root is None:
        return []
    out: list[Item] = []
    for e in _find_all(root, auto.PropertyId.ControlTypeProperty, auto.ControlType.TextControl):
        try:
            lct = (e.CurrentLocalizedControlType or "").lower()
            if not lct.startswith("heading"):
                continue
            name = " ".join((e.CurrentName or "").split())
        except Exception:
            continue
        digits = "".join(ch for ch in lct if ch.isdigit())
        if name:
            out.append(Item(name, "heading", _bbox(e), int(digits) if digits else 0))
        if len(out) >= limit:
            break
    return out


_ROLE_TYPES = (
    "ButtonControl",
    "HyperlinkControl",
    "MenuItemControl",
    "ListItemControl",
    "TabItemControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "TreeItemControl",
    "SplitButtonControl",
    "EditControl",
    "ComboBoxControl",
)


def find_named(target: str, limit: int = 12) -> list[Item]:
    """Deep search of the foreground window for interactive controls whose name
    contains ``target`` (exact matches first). Used when a control isn't in the
    shallow snapshot — typically a link or button deep inside a web page."""
    import uiautomation as auto

    fg = _fg()
    if fg is None:
        return []
    want = " ".join(target.lower().split())
    exact: list[Item] = []
    partial: list[Item] = []
    for ct_name in _ROLE_TYPES:
        ct = getattr(auto.ControlType, ct_name)
        for e in _find_all(fg.Element, auto.PropertyId.ControlTypeProperty, ct):
            try:
                if e.CurrentIsOffscreen or _area(e) <= 0:
                    continue
                name = " ".join((e.CurrentName or "").split())
            except Exception:
                continue
            if not name:
                continue
            low = name.lower()
            item = Item(name, ct_name.replace("Control", ""), _bbox(e))
            if low == want:
                exact.append(item)
            elif want in low:
                partial.append(item)
        if len(exact) >= limit:
            break
    return (exact + partial)[:limit]
