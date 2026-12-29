"""Foreground visual grounding; pixels are held in RAM and processed locally."""
from __future__ import annotations
import base64
import io
import time
from dataclasses import dataclass


@dataclass
class VisualFrame:
    hwnd: int
    app: str
    title: str
    rect: tuple[int, int, int, int]
    image: object
    captured_at: float

    def data_url(self):
        out = io.BytesIO()
        # The full-resolution frame remains available for click validation.
        # Compact only the model's copy; normalized coordinates stay invariant.
        from PIL import Image
        image=self.image.copy()
        image.thumbnail((896,672),Image.Resampling.LANCZOS)
        image.save(out,"JPEG",quality=82)
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")

    def point(self, x: int, y: int):
        if type(x) is not int or type(y) is not int or not (15 <= x <= 985 and 15 <= y <= 985):
            return None
        l,t,r,b = self.rect
        return l+round((r-l-1)*x/1000), t+round((b-t-1)*y/1000)

    def same_target(self, other, x: int, y: int):
        if (not other or self.point(x,y) is None or self.hwnd != other.hwnd or
                (self.app,self.title,self.rect,self.image.size) !=
                (other.app,other.title,other.rect,other.image.size)):
            return False
        from PIL import ImageChops, ImageStat
        w,h = self.image.size
        px,py = round((w-1)*x/1000),round((h-1)*y/1000)
        radius = max(18,min(w,h)//25)
        box = (max(0,px-radius),max(0,py-radius),min(w,px+radius+1),min(h,py+radius+1))
        patch = ImageChops.difference(self.image.crop(box),other.image.crop(box))
        mean = sum(ImageStat.Stat(patch).mean)/3
        gray = patch.convert("L")
        changed = sum(gray.histogram()[24:])/max(1,gray.width*gray.height)
        coarse=ImageChops.difference(self.image.resize((64,64)),other.image.resize((64,64)))
        context_mean=sum(ImageStat.Stat(coarse).mean)/3
        return mean <= 2.5 and changed <= .025 and context_mean<=5


def _visible_client_bounds(hwnd):
    """Only use screen pixels for an unobstructed current foreground client."""
    import ctypes
    from ctypes import wintypes
    u=ctypes.windll.user32
    u.GetForegroundWindow.restype=wintypes.HWND
    u.WindowFromPoint.argtypes=[wintypes.POINT];u.WindowFromPoint.restype=wintypes.HWND
    u.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];u.GetAncestor.restype=wintypes.HWND
    if int(u.GetForegroundWindow() or 0)!=hwnd:return None
    rect=wintypes.RECT();origin=wintypes.POINT(0,0)
    if not u.GetClientRect(hwnd,ctypes.byref(rect)) or not u.ClientToScreen(hwnd,ctypes.byref(origin)):return None
    w,h=rect.right-rect.left,rect.bottom-rect.top
    if w<60 or h<60:return None
    l,t=origin.x,origin.y;r,b=l+w,t+h
    # Refuse desktop edges and other visible windows in the sample grid. The
    # eventual visual click independently verifies exact-point ownership.
    vl,vt=u.GetSystemMetrics(76),u.GetSystemMetrics(77)
    vr,vb=vl+u.GetSystemMetrics(78),vt+u.GetSystemMetrics(79)
    if l<vl or t<vt or r>vr or b>vb:return None
    for xf in (.06,.25,.5,.75,.94):
        for yf in (.06,.25,.5,.75,.94):
            hit=u.WindowFromPoint(wintypes.POINT(l+round((w-1)*xf),t+round((h-1)*yf)))
            if not hit or int(u.GetAncestor(hit,2) or 0)!=hwnd:return None
    return l,t,r,b


def _visible_client_image(hwnd):
    """Foreground compositor screenshot, cropped to client and rechecked."""
    from PIL import Image
    import mss
    before=_visible_client_bounds(hwnd)
    if not before:return None,None
    l,t,r,b=before
    with mss.MSS() as grabber:
        pixels=grabber.grab({"left":l,"top":t,"width":r-l,"height":b-t})
    if _visible_client_bounds(hwnd)!=before:return None,None
    return before,Image.frombytes("RGB",pixels.size,pixels.bgra,"raw","BGRX")


def capture_frame(snapshot):
    import sys
    if sys.platform=="darwin":
        from relay.macos.native import capture_frame as capture
        return capture(snapshot)
    try:
        import ctypes
        from ctypes import wintypes
        from relay.system.windows import foreground
        from relay.perception.ocr import _capture_window_printwindow,attach_thread_to_active_desktop
        from relay.agent.desktop import _protected, _unsafe_app
        from PIL import Image, ImageStat
        if snapshot is None or snapshot.dialogs or _protected(snapshot.focus) or _unsafe_app(snapshot):return None
        attach_thread_to_active_desktop()
        window=foreground()
        if not window or (snapshot.foreground_hwnd and window.hwnd!=snapshot.foreground_hwnd) or window.title!=snapshot.foreground_title or window.app!=snapshot.foreground_app:return None
        # Chromium and other GPU-composited apps can return blank/stale
        # PrintWindow surfaces. Prefer actual visible client pixels, but only
        # while the foreground client passes geometric ownership checks.
        bounds=image=None
        try:
            bounds,image=_visible_client_image(window.hwnd)
        except Exception:
            pass
        if image is None or max(ImageStat.Stat(image).stddev)<1:
            rect=wintypes.RECT()
            if not ctypes.windll.user32.GetWindowRect(window.hwnd,ctypes.byref(rect)):return None
            bounds=(rect.left,rect.top,rect.right,rect.bottom)
            image=_capture_window_printwindow(window.hwnd)
        latest=foreground()
        if image is None or latest is None or (latest.hwnd,latest.app,latest.title)!=(window.hwnd,window.app,window.title):return None
        if image.size!=(bounds[2]-bounds[0],bounds[3]-bounds[1]):return None
        image=image.convert("RGB")
        image.thumbnail((1280,900),Image.Resampling.LANCZOS)
        if max(ImageStat.Stat(image).stddev)<1:return None
        return VisualFrame(window.hwnd,window.app,window.title,bounds,image,time.monotonic())
    except Exception:return None


def capture_image(snapshot):
    frame=capture_frame(snapshot)
    return frame.data_url() if frame else None


def point_owned(hwnd: int, point: tuple[int,int]) -> bool:
    """A visual click must not hit another window or an overlay."""
    import sys
    if sys.platform=="darwin":
        from relay.macos.native import point_owned as owned
        return owned(hwnd,point)
    try:
        import ctypes
        from ctypes import wintypes
        u=ctypes.windll.user32
        u.WindowFromPoint.argtypes=[wintypes.POINT]
        u.WindowFromPoint.restype=wintypes.HWND
        u.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
        u.GetAncestor.restype=wintypes.HWND
        hit=u.WindowFromPoint(wintypes.POINT(*point))
        rect=wintypes.RECT();origin=wintypes.POINT(0,0)
        if not u.GetClientRect(hwnd,ctypes.byref(rect)) or not u.ClientToScreen(hwnd,ctypes.byref(origin)):
            return False
        in_client=origin.x<=point[0]<origin.x+rect.right and origin.y<=point[1]<origin.y+rect.bottom
        return bool(in_client and hit and int(u.GetAncestor(hit,2) or 0)==hwnd and int(u.GetForegroundWindow() or 0)==hwnd)
    except Exception:
        return False
