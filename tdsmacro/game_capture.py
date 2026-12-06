"""Explicit one-frame Windows client capture for passive TDS calibration."""
from __future__ import annotations

import argparse
import ctypes as C
from ctypes import wintypes as W
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from .calibration import Binding, Viewport
from .desktop import capture_pixels, configure_dpi
from .profile import identifier, write_json
from .visual import Frame


SAMPLES = (
    "lobby", "map-list", "vip-map", "mode-modifiers-speed", "loading", "camera-anchor",
    "loadout-idle", "loadout-hover-price", "placement-mode", "placement-legal", "placement-illegal",
    "placement-confirmed", "placement-rejected", "tower-selected", "tower-wrong-selected",
    "upgrade-quote", "upgrade-path-choice", "upgrade-confirmed", "upgrade-rejected",
    "dj-track", "commander-ready", "ability-effect", "enemy-count", "guardian-hp",
    "results", "disconnect", "unknown-game-screen",
    "camera-shifted", "tower-slot-empty", "same-type-other-slot", "auto-skip", "victory", "defeat",
    "client-ready", "tds-joining", "map-list-no-cataclysm", "map-confirmed", "lifecycle-loadout",
    "solo-mode", "fallen-vote", "modifier-before", "modifier-after", "modifiers-confirmed", "speed-normal",
    "speed-double", "camera-spawn", "camera-overview", "camera-centered", "camera-oriented", "match-ready",
    "match-start", "play-again", "repeat-transition", "rejoin",
)


@dataclass(frozen=True)
class Client:
    handle: int
    process_id: int
    rect: tuple[int,int,int,int]
    monitor_rect: tuple[int,int,int,int]
    dpi: int
    monitor_name: str
    fills_monitor: bool

    @property
    def size(self):
        x,y,right,bottom = self.rect
        return right-x,bottom-y


class WindowsCapture:
    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Passive game capture requires an interactive Windows desktop.")
        self.user = C.WinDLL("user32",use_last_error=True)
        self.kernel = C.WinDLL("kernel32",use_last_error=True)

        class Monitor(C.Structure):
            _fields_ = [("size",W.DWORD),("rect",W.RECT),("work",W.RECT),
                        ("flags",W.DWORD),("name",W.WCHAR*32)]

        self.monitor_type = Monitor
        self.window_callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        for dll,name,args,result in (
            (self.user,"GetForegroundWindow",[],W.HWND),
            (self.user,"GetWindowThreadProcessId",[W.HWND,C.POINTER(W.DWORD)],W.DWORD),
            (self.user,"GetClientRect",[W.HWND,C.POINTER(W.RECT)],W.BOOL),
            (self.user,"ClientToScreen",[W.HWND,C.POINTER(W.POINT)],W.BOOL),
            (self.user,"GetDpiForWindow",[W.HWND],W.UINT),
            (self.user,"IsIconic",[W.HWND],W.BOOL),
            (self.user,"IsWindowVisible",[W.HWND],W.BOOL),
            (self.user,"EnumWindows",[self.window_callback,W.LPARAM],W.BOOL),
            (self.user,"WindowFromPoint",[W.POINT],W.HWND),
            (self.user,"GetAncestor",[W.HWND,W.UINT],W.HWND),
            (self.user,"MonitorFromWindow",[W.HWND,W.DWORD],W.HMONITOR),
            (self.user,"GetMonitorInfoW",[W.HMONITOR,C.POINTER(Monitor)],W.BOOL),
            (self.kernel,"OpenProcess",[W.DWORD,W.BOOL,W.DWORD],W.HANDLE),
            (self.kernel,"QueryFullProcessImageNameW",[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)],W.BOOL),
            (self.kernel,"CloseHandle",[W.HANDLE],W.BOOL),
        ):
            function = getattr(dll,name)
            function.argtypes,function.restype = args,result

    def process_name(self, pid):
        handle = self.kernel.OpenProcess(0x1000,False,pid)  # Query limited metadata.
        if not handle:
            raise OSError("Cannot verify the foreground executable.")
        try:
            name, size = C.create_unicode_buffer(32768), W.DWORD(32768)
            if not self.kernel.QueryFullProcessImageNameW(handle,0,name,C.byref(size)):
                raise OSError("Cannot verify the foreground executable.")
            return Path(name.value).name.casefold()
        finally:
            self.kernel.CloseHandle(handle)

    def is_foreground(self, client):
        return self.user.GetForegroundWindow() == client.handle and not self.user.IsIconic(client.handle)

    def still_exists(self, client):
        pid = W.DWORD()
        return bool(self.user.GetWindowThreadProcessId(client.handle, C.byref(pid)) and pid.value == client.process_id)

    def player_window_visible(self):
        found = False
        checked = set()

        @self.window_callback
        def inspect(window, _data):
            nonlocal found
            if self.user.IsWindowVisible(window):
                pid = W.DWORD()
                self.user.GetWindowThreadProcessId(window, C.byref(pid))
                if pid.value and pid.value not in checked:
                    checked.add(pid.value)
                    try:
                        found = self.process_name(pid.value) == "robloxplayerbeta.exe"
                    except OSError:
                        pass
            return not found

        complete = self.user.EnumWindows(inspect, 0)
        return found if complete or found else None

    def foreground(self):
        window = self.user.GetForegroundWindow()
        if not window or self.user.IsIconic(window):
            raise OSError("Put a visible Roblox Player window in the foreground.")
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(window,C.byref(pid))
        if not pid.value or self.process_name(pid.value) != "robloxplayerbeta.exe":
            raise OSError("The foreground executable is outside the supported Roblox Player.")
        origin, rect = W.POINT(), W.RECT()
        if not self.user.GetClientRect(window,C.byref(rect)) or not self.user.ClientToScreen(window,C.byref(origin)):
            raise OSError("Cannot identify the foreground client area.")
        dpi = self.user.GetDpiForWindow(window)
        monitor = self.monitor_type()
        monitor.size = C.sizeof(monitor)
        handle = self.user.MonitorFromWindow(window,0)
        if not dpi or not handle or not self.user.GetMonitorInfoW(handle,C.byref(monitor)):
            raise OSError("Cannot determine the target monitor and effective DPI.")
        bounds = origin.x,origin.y,origin.x+rect.right,origin.y+rect.bottom
        left,top,right,bottom = monitor.rect.left,monitor.rect.top,monitor.rect.right,monitor.rect.bottom
        x,y,r,b = bounds
        if not (left <= x < r <= right and top <= y < b <= bottom) or rect.right*rect.bottom > 20_000_000:
            raise OSError("The client must be fully visible on one monitor.")
        for px in (x,(x+r)//2,r-1):
            for py in (y,(y+b)//2,b-1):
                visible = self.user.WindowFromPoint(W.POINT(px,py))
                if not visible or self.user.GetAncestor(visible,2) != window:
                    raise OSError("The Roblox client may be occluded.")
        return Client(window,pid.value,bounds,(left,top,right,bottom),dpi,monitor.name,
                      bounds == (left,top,right,bottom))


def capture_visible(source, screenshot=capture_pixels, *, verify=None):
    before = source.foreground()
    if verify:
        verify(before)
    stamp = time.monotonic()
    image = screenshot(before.rect)
    after = source.foreground()
    if before != after or image.size != before.size:
        raise OSError("Focus, geometry or DPI changed during capture.")
    if not any(lo != hi for lo, hi in image.getextrema()):
        raise OSError("The client produced a blank screenshot.")
    return before, stamp, image


def capture_sample(directory, label, *, mode, language, scale, binding=None,
                   source=None, screenshot=capture_pixels, sequence=None):
    if label not in SAMPLES:
        raise ValueError("Select a named capture from the TDS evidence checklist.")
    if not identifier(language):
        raise ValueError("Use a short UI language code such as en.")
    before, stamp, image = capture_visible(source or WindowsCapture(), screenshot)
    viewport = Viewport(before.size,before.dpi,mode,language,scale)
    evidence = None
    if binding:
        verified = binding.observe(Frame(1,stamp,image,before.rect),viewport)
        if verified is not None:
            evidence = {name:{"matched":reading.value,"similarity":reading.quality}
                        for name,reading in verified.items()}

    folder = directory / (f"{sequence:03d}-{label}" if sequence else f"{label}-{uuid4().hex[:12]}")
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version":1,"label":label,"utc":datetime.now(timezone.utc).isoformat(),
        "capture_backend":"Visible Win32 client rectangle via Pillow",
        "executable":"RobloxPlayerBeta.exe","viewport":asdict(viewport),
        "client_rect":before.rect,"monitor_rect":before.monitor_rect,"monitor_name":before.monitor_name,
        "client_fills_monitor":before.fills_monitor,
        "declared_settings":["mode","language","ui_scale_percent"],
        "binding":binding.id if binding else None,"binding_evidence":evidence,
        "sequence":sequence,
    }
    with TemporaryDirectory(prefix="capture-", dir=directory) as staging:
        draft = Path(staging) / "pair"
        draft.mkdir()
        image.save(draft / "client.png")
        write_json(draft / "capture.json", manifest)
        draft.rename(folder)
    return folder


def capture_burst(directory, label, *, count, source=None, **options):
    """Keep a short sequence together. Any failed focus/geometry check ends it."""
    if type(count) is not int or not 1 <= count <= 8:
        raise ValueError("Choose between one and eight full client captures.")
    source = source or WindowsCapture()
    parent = directory if count == 1 else directory / f"{label}-burst-{uuid4().hex[:12]}"
    captures = []
    issue = None
    for number in range(count):
        started = time.monotonic()
        try:
            path = capture_sample(parent, label, source=source, **options)
        except OSError as error:
            if not captures:
                raise
            issue = str(error)
            break
        captures.append(path)
        if number+1 < count:
            time.sleep(max(0.0, .5-(time.monotonic()-started)))
    return parent if count > 1 else captures[0], captures, issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--sample",choices=SAMPLES,required=True)
    parser.add_argument("--mode",choices=("windowed","fullscreen"),required=True)
    parser.add_argument("--language",required=True)
    parser.add_argument("--ui-scale",type=int,required=True)
    parser.add_argument("--delay",type=int,choices=range(2,16),default=5,metavar="2..15")
    parser.add_argument("--frames",type=int,choices=range(1,9),default=1,metavar="1..8")
    parser.add_argument("--binding",type=Path)
    args = parser.parse_args()
    try:
        configure_dpi()
        source = WindowsCapture()
        binding = Binding.load(args.binding) if args.binding else None
        print(f"Switch to the Roblox Player within {args.delay} seconds.",flush=True)
        time.sleep(args.delay)
        folder, captures, issue = capture_burst(args.output,args.sample,count=args.frames,mode=args.mode,
                                               language=args.language,scale=args.ui_scale,binding=binding,source=source)
    except (OSError,ValueError) as error:
        parser.exit(1,f"{error}\n")
    print(folder)
    if issue:
        parser.exit(1, f"Saved {len(captures)} frames before capture stopped. {issue}\n")


if __name__ == "__main__":
    main()
