"""Pure semantic observation model with native platform adapter."""
import sys
from .semantic import Dialog,ScreenSnapshot,UIElement
if sys.platform=="win32":
    from .events import WinEventMonitor
    from .worker import UIAWorker
elif sys.platform=="darwin":
    WinEventMonitor=None
    def __getattr__(name):
        if name=="UIAWorker":
            from relay.macos.native import MacWorker
            return MacWorker
        raise AttributeError(name)
else:
    # Keep pure observation available on headless build and test hosts.
    def __getattr__(name):
        if name=="WinEventMonitor":
            from .events import WinEventMonitor
            return WinEventMonitor
        if name=="UIAWorker":
            from .worker import UIAWorker
            return UIAWorker
        raise AttributeError(name)
__all__=["Dialog","ScreenSnapshot","UIElement","UIAWorker","WinEventMonitor"]
