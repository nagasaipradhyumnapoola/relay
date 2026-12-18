"""Foreground-only visual capture for the owned, local multimodal model."""
from __future__ import annotations
import base64
import io


def capture_image(snapshot):
    """Return a small JPEG data URL; never capture the whole monitor or write a file.

    The caller must verify the route belongs to LocalRuntime before invoking this.
    No capture on protected surfaces, mismatching windows, or unavailable capture.
    """
    try:
        from relay.system.windows import foreground
        from relay.perception.ocr import _capture_window_printwindow
        from relay.agent.desktop import _protected, _unsafe_app
        from PIL import Image
        if snapshot is None or _protected(snapshot.focus) or _unsafe_app(snapshot):
            return None
        window = foreground()
        if not window or window.title != snapshot.foreground_title or window.app != snapshot.foreground_app:
            return None
        image = _capture_window_printwindow(window.hwnd)
        latest = foreground()
        if image is None or latest is None or (latest.hwnd, latest.title) != (window.hwnd, window.title):
            return None
        image.thumbnail((1280, 900), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=78)
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:
        return None
