"""Capture only a current-process HWND; never fall back to desktop rectangles."""
import ctypes
from ctypes import wintypes
import os


def capture_owned_window(handle):
    if os.name != "nt":
        raise OSError("窗口专属截图仅支持 Windows；不会回退截取桌面")
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    hwnd = user.GetAncestor(wintypes.HWND(int(handle)), 2)  # GA_ROOT: Tk client -> native wrapper
    pid = wintypes.DWORD()
    if not hwnd or not user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or pid.value != os.getpid():
        raise ValueError("截图目标不是当前程序拥有的窗口")
    from PIL import ImageGrab
    # Pillow uses window rendering on Windows, not the composited desktop.
    # No bbox/fallback: failure must not capture another application's content.
    return ImageGrab.grab(window=int(hwnd))
