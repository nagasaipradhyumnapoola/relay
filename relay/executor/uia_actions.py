"""UIA actions that run ON the UIA worker thread.

These re-locate the target element in the CURRENT foreground tree (never reusing a
cached control object from an old observation) and act through native patterns. Re-
locating here is the "revalidate the target immediately before executing" rule made
concrete: if the element is gone, the action fails cleanly instead of clicking a
stale coordinate.

Re-location uses a native UIA search (FindAll by control type, then name match),
which reaches controls deep inside web pages that a bounded Python walk would miss,
with a tie-break on proximity to the last-known bbox centre so the right control is
picked when several share a name.
"""

from __future__ import annotations

TS_DESCENDANTS = 4


def _ua():
    from uiautomation.uiautomation import _AutomationClient

    return _AutomationClient.instance().IUIAutomation


def _walk_find(name: str, role: str, bbox: tuple[int, int, int, int] | None, strict=False):
    import uiautomation as auto

    fg = auto.GetForegroundControl()
    if fg is None and strict:
        return None
    if fg is None:
        try:
            fg = auto.GetRootControl()
        except Exception:
            fg = None
    if fg is None:
        return None
    want_name = " ".join((name or "").split()).lower()
    want_role = (role or "").strip()
    ua = _ua()
    ct = getattr(auto.ControlType, f"{want_role}Control", None) if want_role else None
    if ct is not None:
        cond = ua.CreatePropertyCondition(auto.PropertyId.ControlTypeProperty, ct)
    elif want_name:
        cond = ua.CreatePropertyConditionEx(auto.PropertyId.NameProperty, name.strip(), 1)
    else:
        return None
    try:
        arr = fg.Element.FindAll(TS_DESCENDANTS, cond)
    except Exception:
        return None
    tx = (bbox[0] + bbox[2]) // 2 if bbox else None
    ty = (bbox[1] + bbox[3]) // 2 if bbox else None
    best, best_dist = None, None
    for i in range(arr.Length):
        e = arr.GetElement(i)
        try:
            n = " ".join((e.CurrentName or "").split()).lower()
            if (want_name or strict) and n != want_name:
                continue
            r = e.CurrentBoundingRectangle
            if strict and ((int(r.left), int(r.top), int(r.right), int(r.bottom)) != tuple(bbox or ()) or not e.CurrentIsEnabled or e.CurrentIsOffscreen or e.CurrentIsPassword):
                continue
            if r.right - r.left <= 0 or r.bottom - r.top <= 0:
                continue
            dist = (
                0
                if tx is None
                else abs((r.left + r.right) // 2 - tx) + abs((r.top + r.bottom) // 2 - ty)
            )
        except Exception:
            continue
        if strict and best is not None:
            return None
        if best is None or dist < best_dist:
            best, best_dist = e, dist
    return auto.Control.CreateControlFromElement(best) if best is not None else None


def invoke(name: str, role: str, bbox, strict=False, focus_only=False) -> bool:
    ctrl = _walk_find(name, role, bbox, strict=True) if strict else _walk_find(name, role, bbox)
    if ctrl is None:
        return False
    if focus_only:
        try:
            ctrl.SetFocus()
            return True
        except Exception:
            return False
    try:
        ip = ctrl.GetInvokePattern()
        if ip is not None:
            ip.Invoke()
            return True
    except Exception:
        pass
    # some controls (list items, tabs) expose selection instead of invoke
    try:
        sp = ctrl.GetSelectionItemPattern()
        if sp is not None:
            sp.Select()
            return True
    except Exception:
        pass
    try:  # check boxes / toggle buttons
        tp = ctrl.GetTogglePattern()
        if tp is not None:
            tp.Toggle()
            return True
    except Exception:
        pass
    return False


def set_toggle(name: str, role: str, bbox, desired: bool, cancel) -> bool:
    """Read the actual state immediately before a single toggle. No click guess."""
    ctrl=_walk_find(name,role,bbox,strict=True)
    if ctrl is None or cancel.is_set():
        return False
    try:
        pattern=ctrl.GetTogglePattern()
        current=int(pattern.ToggleState) if pattern is not None else -1
        if current not in (0,1) or cancel.is_set():
            return False
        if bool(current)!=desired:
            pattern.Toggle()
        return True
    except Exception:
        return False


def insert_capture(name,role,bbox,text,still_current,send_unicode):
    """Atomic blank-edit ValuePattern; otherwise focused Unicode input.
    Never replace existing editor content, use shared clipboard, or retry a
    potentially executed action. Runs on the UIA thread."""
    ctrl=_walk_find(name,role,bbox,strict=True)
    if ctrl is None or not still_current():
        return False,"destination changed"
    def focused():
        try:
            import uiautomation as auto
            fc=auto.GetFocusedControl()
            return bool(still_current() and (getattr(ctrl,"HasKeyboardFocus",False) or
                   (fc is not None and _ua().CompareElements(ctrl.Element,fc.Element))))
        except Exception:
            return False
    if not focused():
        return False,"destination is not focused"
    try:
        vp=ctrl.GetValuePattern()
    except Exception:
        vp=None
    if vp is not None:
        try:
            if vp.IsReadOnly:
                return False,"destination is read-only"
            empty=vp.Value==""
        except Exception:
            return False,"destination value could not be checked"
        if empty and role=="Edit":
            if not focused():
                return False,"destination changed before value insertion"
            try:
                vp.SetValue(text)
                return True,"inserted into confirmed empty native edit"
            except Exception:
                return False,"native insertion result uncertain; not repeated"
    if not focused():
        return False,"destination changed before keyboard insertion"
    try:
        send_unicode(text)
        return True,"bounded Unicode insertion; no clipboard"
    except Exception:
        return False,"keyboard insertion result uncertain; not repeated"


def set_value(name: str, role: str, bbox, text: str) -> bool:
    ctrl = _walk_find(name, role, bbox)
    if ctrl is None:
        return False
    try:
        vp = ctrl.GetValuePattern()
        if vp is not None and not vp.IsReadOnly:
            vp.SetValue(text)
            return True
    except Exception:
        pass
    return False


def focus(name: str, role: str, bbox) -> bool:
    ctrl = _walk_find(name, role, bbox)
    if ctrl is None:
        return False
    try:
        ctrl.SetFocus()
        import time

        time.sleep(0.1)
        import uiautomation as auto

        fc = auto.GetFocusedControl()
        if fc is not None and (
            fc.Element == ctrl.Element or getattr(ctrl, "HasKeyboardFocus", False)
        ):
            return True
        return bool(getattr(ctrl, "HasKeyboardFocus", False))
    except Exception:
        return False


def exists(name: str, role: str, bbox) -> bool:
    return _walk_find(name, role, bbox) is not None
