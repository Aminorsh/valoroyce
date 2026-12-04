"""Keep the caption strip above a game that is itself always on top.

Windows keeps all always-on-top windows in one group, ordered by which one was
raised last. A game in windowed fullscreen may mark its own window always on
top, and then every time it takes the focus it goes above the strip, which
looks as if the strip were gone. So a few times a second the strip is put back
on top of that group.

Only our own window is moved. Other windows are only looked at (title,
position, the always-on-top flag), as Alt+Tab or a screen recorder's window
list does; nothing is sent to them.

What happened is written to the log, so a report says whether the strip was
covered, by what, and whether raising it helped.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

Rect = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass
class Win:
    hwnd: int
    title: str
    pid: int
    rect: Rect
    topmost: bool
    visible: bool = True
    cloaked: bool = False  # hidden by the desktop compositor while "visible"


def _overlap(a: Rect, b: Rect) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _covers(rect: Rect, screen: Rect) -> bool:
    if screen[2] <= screen[0] or screen[3] <= screen[1]:
        return False
    return (rect[0] <= screen[0] and rect[1] <= screen[1]
            and rect[2] >= screen[2] and rect[3] >= screen[3])


def first_cover(ours: Rect, my_pid: int, above: Iterable[Win]) -> Win | None:
    """The first window of another program that is above ours in the stacking
    order and overlaps it on screen."""
    for w in above:
        if w.visible and not w.cloaked and w.pid != my_pid and _overlap(ours, w.rect):
            return w
    return None


class Api(Protocol):
    my_pid: int

    def foreground(self) -> int: ...
    def describe(self, hwnd: int) -> Win: ...
    def above(self, hwnd: int) -> Iterable[Win]: ...
    def screen(self, hwnd: int) -> Rect: ...
    def raise_(self, hwnd: int) -> None: ...


class Keeper:
    """Call tick() with the strip's window handle every few hundred ms."""

    def __init__(self, api: Api, log: Callable[[str], None] | None = None):
        self.api = api
        self.log = log or (lambda text: print(text, file=sys.stderr, flush=True))
        self._said: set[tuple] = set()
        self._fg = 0

    def _say(self, key: tuple, text: str) -> None:
        if key not in self._said:  # once per kind of event, not every tick
            self._said.add(key)
            self.log(text)

    def tick(self, hwnd: int) -> None:
        api = self.api
        ours = api.describe(hwnd).rect
        cover = first_cover(ours, api.my_pid, api.above(hwnd))
        if cover is not None:
            api.raise_(hwnd)
            still = first_cover(ours, api.my_pid, api.above(hwnd))
            if still is None:
                self._say(("raised", cover.title),
                          f"caption strip was covered by {_name(cover)}; put it back on top")
            else:
                self._say(("covered", still.title),
                          f"caption strip is covered by {_name(still)} and could not be "
                          "put back on top")
        fg = api.foreground()
        if fg and fg != self._fg:
            self._fg = fg
            win = api.describe(fg)
            if win.pid != api.my_pid and _covers(win.rect, api.screen(fg)):
                on_top = first_cover(ours, api.my_pid, api.above(hwnd)) is None
                self._say(("fullscreen", win.title, win.topmost, on_top),
                          f"fullscreen window in front: {_name(win)}; "
                          f"caption strip above it: {'yes' if on_top else 'no'}")


def _name(w: Win) -> str:
    return f"\"{w.title or '(no title)'}\" ({'always on top' if w.topmost else 'normal'})"


class Win32:
    """The few user32 calls the keeper needs. Windows only."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._c, self._w = ctypes, wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        H = wintypes.HWND
        u.GetWindow.argtypes, u.GetWindow.restype = [H, wintypes.UINT], H
        u.GetForegroundWindow.argtypes, u.GetForegroundWindow.restype = [], H
        u.IsWindowVisible.argtypes, u.IsWindowVisible.restype = [H], wintypes.BOOL
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
        u.GetWindowLongW.argtypes, u.GetWindowLongW.restype = [H, ctypes.c_int], wintypes.LONG
        u.GetWindowThreadProcessId.argtypes = [H, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowTextW.argtypes = [H, wintypes.LPWSTR, ctypes.c_int]
        u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.UINT]
        u.MonitorFromWindow.argtypes, u.MonitorFromWindow.restype = [H, wintypes.DWORD], wintypes.HMONITOR
        u.GetMonitorInfoW.argtypes, u.GetMonitorInfoW.restype = [wintypes.HMONITOR, ctypes.c_void_p], wintypes.BOOL
        self._u = u
        try:
            self._dwm = ctypes.WinDLL("dwmapi")
        except OSError:
            self._dwm = None
        self.my_pid = os.getpid()

    def foreground(self) -> int:
        return self._u.GetForegroundWindow() or 0

    def describe(self, hwnd: int) -> Win:
        c, w, u = self._c, self._w, self._u
        r = w.RECT()
        u.GetWindowRect(hwnd, c.byref(r))
        pid = w.DWORD()
        u.GetWindowThreadProcessId(hwnd, c.byref(pid))
        buf = c.create_unicode_buffer(256)
        u.GetWindowTextW(hwnd, buf, 256)  # reads the stored title; sends nothing to the window
        cloaked = c.c_int(0)
        if self._dwm is not None:
            self._dwm.DwmGetWindowAttribute(w.HWND(hwnd), 14, c.byref(cloaked), 4)  # DWMWA_CLOAKED
        return Win(hwnd, buf.value, pid.value, (r.left, r.top, r.right, r.bottom),
                   topmost=bool(u.GetWindowLongW(hwnd, -20) & 0x8),  # GWL_EXSTYLE, WS_EX_TOPMOST
                   visible=bool(u.IsWindowVisible(hwnd)), cloaked=bool(cloaked.value))

    def above(self, hwnd: int) -> Iterable[Win]:
        h = self._u.GetWindow(hwnd, 3)  # GW_HWNDPREV: the next window up
        for _ in range(1000):
            if not h:
                return
            yield self.describe(h)
            h = self._u.GetWindow(h, 3)

    def screen(self, hwnd: int) -> Rect:
        c, w = self._c, self._w

        class MonitorInfo(c.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT),
                        ("dwFlags", w.DWORD)]

        info = MonitorInfo()
        info.cbSize = c.sizeof(info)
        mon = self._u.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not self._u.GetMonitorInfoW(mon, c.byref(info)):
            return (0, 0, 0, 0)
        m = info.rcMonitor
        return (m.left, m.top, m.right, m.bottom)

    def raise_(self, hwnd: int) -> None:
        # HWND_TOPMOST puts it at the top of the always-on-top group.
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER: the game keeps the focus.
        self._u.SetWindowPos(hwnd, self._w.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x200)
