import sys

import pytest

from valoroyce.ontop import Keeper, Win, first_cover

SCREEN = (0, 0, 1920, 1080)
STRIP = (480, 800, 1440, 1000)
ME, GAME = 100, 200


class FakeDesktop:
    """A stacking order, top first, and a raise that may or may not work."""

    def __init__(self, stack: list[Win], raise_works: bool = True):
        self.stack = stack
        self.raise_works = raise_works
        self.raised = 0
        self.my_pid = ME
        self.fg = 0

    def _ours(self) -> Win:
        return next(w for w in self.stack if w.pid == ME and w.rect == STRIP)

    def foreground(self) -> int:
        return self.fg

    def describe(self, hwnd: int) -> Win:
        return next(w for w in self.stack if w.hwnd == hwnd)

    def above(self, hwnd: int):
        for w in self.stack:
            if w.hwnd == hwnd:
                return
            yield w

    def screen(self, hwnd: int):
        return SCREEN

    def raise_(self, hwnd: int) -> None:
        self.raised += 1
        if self.raise_works:
            ours = self.describe(hwnd)
            self.stack.remove(ours)
            self.stack.insert(0, ours)


def strip() -> Win:
    return Win(1, "", ME, STRIP, topmost=True)


def game(topmost=True) -> Win:
    return Win(2, "VALORANT", GAME, SCREEN, topmost=topmost)


def run(desk: FakeDesktop, ticks: int = 1) -> list[str]:
    said: list[str] = []
    keeper = Keeper(desk, log=said.append)
    for _ in range(ticks):
        keeper.tick(1)
    return said


def test_strip_on_top_is_left_alone():
    desk = FakeDesktop([strip(), game()])
    assert run(desk) == []
    assert desk.raised == 0


def test_game_above_the_strip_is_put_below_again_and_said_once():
    desk = FakeDesktop([game(), strip()])
    said = run(desk, ticks=3)
    assert desk.stack[0].hwnd == 1 and desk.raised == 1
    assert len(said) == 1 and "VALORANT" in said[0] and "put it back on top" in said[0]


def test_a_raise_that_does_not_work_is_reported_once_not_every_tick():
    desk = FakeDesktop([game(), strip()], raise_works=False)
    said = run(desk, ticks=5)
    assert desk.raised == 5  # it keeps trying
    assert len(said) == 1 and "could not be put back on top" in said[0]


def test_our_own_windows_and_hidden_ones_do_not_count_as_covering():
    menu = Win(3, "menu", ME, STRIP, topmost=True)
    hidden = Win(4, "hidden", GAME, SCREEN, topmost=True, visible=False)
    cloaked = Win(5, "Settings", 300, SCREEN, topmost=True, cloaked=True)
    elsewhere = Win(6, "clock", 300, (0, 0, 100, 50), topmost=True)
    assert first_cover(STRIP, ME, [menu, hidden, cloaked, elsewhere]) is None
    assert first_cover(STRIP, ME, [menu, game()]).title == "VALORANT"


def test_a_fullscreen_window_in_front_is_described_in_the_log():
    desk = FakeDesktop([strip(), game(topmost=False)])
    desk.fg = 2
    said = run(desk, ticks=2)
    assert said == ['fullscreen window in front: "VALORANT" (normal); caption strip above it: yes']


@pytest.mark.skipif(sys.platform != "win32", reason="user32 is Windows-only")
def test_win32_api_reads_the_desktop():
    from valoroyce.ontop import Win32

    api = Win32()
    fg = api.foreground()
    if fg:
        api.describe(fg)
        api.screen(fg)
