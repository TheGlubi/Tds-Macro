"""Visible desktop capture and bounded input for the owned offline test window."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
import os
import sys
import threading
import time

from PIL import ImageGrab
from .visual import Frame, SIZE


@dataclass(frozen=True)
class Target:
    handle: int
    canvas: int
    bounds: tuple[int, int, int, int]


def configure_dpi():
    if sys.platform == "win32":
        C.windll.user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))


class Windows:
    def __init__(self):
        self.user = C.WinDLL("user32", use_last_error=True)
        for name, args, result in (
            ("GetAncestor", [W.HWND, W.UINT], W.HWND),
            ("WindowFromPoint", [W.POINT], W.HWND),
            ("GetForegroundWindow", [], W.HWND),
            ("GetWindowThreadProcessId", [W.HWND, C.POINTER(W.DWORD)], W.DWORD),
            ("ClientToScreen", [W.HWND, C.POINTER(W.POINT)], W.BOOL),
            ("GetClientRect", [W.HWND, C.POINTER(W.RECT)], W.BOOL),
            ("SetCursorPos", [C.c_int, C.c_int], W.BOOL),
            ("GetAsyncKeyState", [C.c_int], C.c_short),
        ):
            method = getattr(self.user, name)
            method.argtypes, method.restype = args, result

    def hot_stop(self):
        return bool(self.user.GetAsyncKeyState(0x77) & 0x8000)  # F8

    def safe(self, target):
        root = self.user.GetAncestor(target.handle, 2)
        if not root or root != self.user.GetForegroundWindow():
            return False
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(root, C.byref(pid))
        origin, rect = W.POINT(), W.RECT()
        if (pid.value != os.getpid() or not self.user.ClientToScreen(target.canvas, C.byref(origin))
                or not self.user.GetClientRect(target.canvas, C.byref(rect))):
            return False
        return target.bounds == (origin.x, origin.y, origin.x+rect.right, origin.y+rect.bottom)

    def click(self, target, point, stopped):
        class Mouse(C.Structure):
            _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                        ("flags", W.DWORD), ("time", W.DWORD), ("extra", C.c_size_t)]

        class Input(C.Structure):
            _fields_ = [("type", W.DWORD), ("mouse", Mouse)]

        send = self.user.SendInput
        send.argtypes, send.restype = [W.UINT, C.POINTER(Input), C.c_int], W.UINT
        x, y = point
        if self.user.GetAsyncKeyState(0x01) & 0x8000 or not self.safe(target) or not self.user.SetCursorPos(x, y):
            return False
        hwnd = self.user.WindowFromPoint(W.POINT(x, y))
        if (not hwnd or self.user.GetAncestor(hwnd, 2) != self.user.GetAncestor(target.handle, 2)
                or not self.safe(target) or stopped()):
            return False
        events = (Input * 2)(Input(0, Mouse(flags=2)), Input(0, Mouse(flags=4)))
        emitted = send(2, events, C.sizeof(Input))
        if emitted == 1:
            send(1, C.byref(events[1]), C.sizeof(Input))
        return emitted == 2

    def close(self):
        pass


class X11:
    def __init__(self):
        self.x = C.CDLL("libX11.so.6")
        self.test = C.CDLL("libXtst.so.6")
        pointer, window, integer = C.c_void_p, C.c_ulong, C.c_int
        ip, wp = C.POINTER(integer), C.POINTER(window)
        for library, name, args, result in (
            (self.x, "XOpenDisplay", [C.c_char_p], pointer),
            (self.x, "XCloseDisplay", [pointer], integer),
            (self.x, "XDefaultRootWindow", [pointer], window),
            (self.x, "XGetInputFocus", [pointer, wp, ip], integer),
            (self.x, "XQueryTree", [pointer, window, wp, wp, C.POINTER(wp), C.POINTER(C.c_uint)], integer),
            (self.x, "XFree", [pointer], integer),
            (self.x, "XTranslateCoordinates", [pointer, window, window, integer, integer, ip, ip, wp], integer),
            (self.x, "XQueryPointer", [pointer, window, wp, wp, ip, ip, ip, ip, C.POINTER(C.c_uint)], integer),
            (self.x, "XKeysymToKeycode", [pointer, window], C.c_ubyte),
            (self.x, "XQueryKeymap", [pointer, C.c_void_p], integer),
            (self.x, "XSync", [pointer, integer], integer),
            (self.test, "XTestFakeMotionEvent", [pointer, integer, integer, integer, window], integer),
            (self.test, "XTestFakeButtonEvent", [pointer, C.c_uint, integer, window], integer),
        ):
            method = getattr(library, name)
            method.argtypes, method.restype = args, result
        self.display = self.x.XOpenDisplay(None)
        if not self.display:
            raise OSError("Cannot open the X11 display.")
        self.root = self.x.XDefaultRootWindow(self.display)
        self.stop_code = self.x.XKeysymToKeycode(self.display, 0xffc5)

    def hot_stop(self):
        keys = (C.c_ubyte * 32)()
        code = self.stop_code
        return bool(code and self.x.XQueryKeymap(self.display, keys) and keys[code//8] & (1 << (code % 8)))

    def parent(self, window):
        root, parent, children, count = C.c_ulong(), C.c_ulong(), C.POINTER(C.c_ulong)(), C.c_uint()
        ok = self.x.XQueryTree(self.display, window, C.byref(root), C.byref(parent),
                               C.byref(children), C.byref(count))
        if children:
            self.x.XFree(children)
        return parent.value if ok else 0

    def safe(self, target):
        focus, revert = C.c_ulong(), C.c_int()
        self.x.XGetInputFocus(self.display, C.byref(focus), C.byref(revert))
        if focus.value in (0, 1, self.root):
            return False
        # Tk and the window manager may use different wrapper windows.
        known = {target.handle, self.parent(target.handle)}
        window = focus.value
        for _ in range(8):
            if window in known:
                break
            if window in (0, self.root):
                return False
            window = self.parent(window)
        else:
            return False
        x, y, child = C.c_int(), C.c_int(), C.c_ulong()
        return bool(self.x.XTranslateCoordinates(self.display, target.canvas, self.root, 0, 0,
                                                 C.byref(x), C.byref(y), C.byref(child))
                    and target.bounds[:2] == (x.value, y.value))

    def pointer_info(self, window):
        child, root = C.c_ulong(), C.c_ulong()
        root_x, root_y, win_x, win_y = C.c_int(), C.c_int(), C.c_int(), C.c_int()
        mask = C.c_uint()
        valid = self.x.XQueryPointer(self.display, window, C.byref(root), C.byref(child),
                                     C.byref(root_x), C.byref(root_y), C.byref(win_x), C.byref(win_y),
                                     C.byref(mask))
        return (child.value, mask.value) if valid else (0, 0)

    def pointer_over(self, target):
        current = self.root
        for _ in range(12):
            child, mask = self.pointer_info(current)
            if child == target.canvas:
                return not mask & (1 << 8)
            if not child:
                return False
            current = child
        return False

    def click(self, target, point, stopped):
        _, mask = self.pointer_info(self.root)
        if mask & (1 << 8) or not self.safe(target):
            return False
        self.test.XTestFakeMotionEvent(self.display, -1, *point, 0)
        self.x.XSync(self.display, 0)
        if not self.pointer_over(target) or not self.safe(target) or stopped():
            return False
        pressed = self.test.XTestFakeButtonEvent(self.display, 1, 1, 0)
        try:
            return bool(pressed)
        finally:
            if pressed:
                self.test.XTestFakeButtonEvent(self.display, 1, 0, 0)
                self.x.XSync(self.display, 0)

    def close(self):
        self.x.XCloseDisplay(self.display)


class Desktop:
    def __init__(self, target):
        self.target = target
        self.native = Windows() if sys.platform == "win32" else X11()
        self.frame_id = 0

    def capture(self):
        target = self.target()
        if target is None:
            return None
        stamp = time.monotonic()
        image = capture_pixels(target.bounds)
        self.frame_id += 1
        return Frame(self.frame_id, stamp, image, target.bounds)

    def click(self, frame, point, stopped):
        target = self.target()
        x, y = point
        if (target is None or frame.bounds != target.bounds or time.monotonic()-frame.timestamp > .35
                or not 0 <= x < SIZE[0] or not 0 <= y < SIZE[1] or stopped()):
            return False
        return self.native.click(target, (target.bounds[0]+x, target.bounds[1]+y), stopped)

    def close(self):
        self.native.close()


def capture_pixels(bounds):
    if sys.platform == "win32":
        return ImageGrab.grab(bbox=bounds, all_screens=True).convert("RGB")
    return ImageGrab.grab(bbox=bounds, xdisplay=os.environ.get("DISPLAY")).convert("RGB")


class InputArbiter:
    """Every click, including recovery, crosses the same policy boundary."""

    def __init__(self, backend, is_mock=True):
        self.backend = backend
        self.is_mock = is_mock
        self.generation = 0
        self.stopped = threading.Event()
        self.paused = threading.Event()
        self.lock = threading.Lock()

    def stop(self):
        self.stopped.set()

    def cancelled(self):
        return self.stopped.is_set() or self.paused.is_set()

    def send(self, generation, frame, point):
        with self.lock:
            if not self.is_mock or generation != self.generation or self.cancelled():
                return False
            return self.backend.click(frame, point, self.cancelled)
