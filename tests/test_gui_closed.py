from __future__ import annotations

import tkinter as tk

import pytest

from parking.app import Application

from .test_app import write_app_config

try:
    _probe = tk.Tk()
    _probe.destroy()
except Exception:  # Tk が使えない環境（DISPLAY 無し等）
    pytest.skip("Tk が使えないため GUI テストを skip", allow_module_level=True)

from parking.gui import ParkingGui  # noqa: E402


@pytest.fixture
def gui_app(tmp_path):
    app = Application(write_app_config(tmp_path))
    gui = ParkingGui(app, poll_interval_ms=200, fullscreen=False)
    gui._root.geometry("800x480+0+0")
    gui._root.update()
    yield app, gui
    gui._destroy_safely()


def press(w):
    w.event_generate("<ButtonPress-1>")
    try:
        w.event_generate("<ButtonRelease-1>")
    except tk.TclError:
        pass  # 押下で自身が破棄された場合
    w._root().update()


class _Clock:
    """gui の時刻を差し替えるためのフェイク（実時間 sleep を使わない）。"""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_no_toggle_without_confirm(gui_app):
    app, gui = gui_app
    press(gui._close_button)
    assert gui._confirm is not None
    assert app.state_snapshot()["closed"] is False


def test_cancel_keeps_state(gui_app):
    app, gui = gui_app
    press(gui._close_button)
    press(gui._confirm_cancel)
    assert gui._confirm is None
    assert app.state_snapshot()["closed"] is False


def test_confirm_does_not_open_twice(gui_app):
    _app, gui = gui_app
    press(gui._close_button)
    first = gui._confirm
    gui._open_confirm()
    press(gui._close_button)
    assert gui._confirm is first


def test_close_then_release_via_confirm(gui_app):
    app, gui = gui_app
    clock = _Clock()
    gui._clock = clock
    for _ in range(85):
        app._handle_entry()
    press(gui._close_button)
    press(gui._confirm_ok)
    clock.now += 1.0  # 確認直後の猶予を過ぎてから次の操作
    assert app.state_snapshot()["closed"] is True
    assert gui._status_word.get() == "閉"
    assert gui._close_button_text.get() == "閉を解除"
    # 閉の間も台数は出し続ける
    assert gui._current_value.get() == "85"
    press(gui._close_button)
    assert gui._confirm_sub.get() == "解除すると「混」になります"
    press(gui._confirm_ok)
    clock.now += 1.0
    assert app.state_snapshot()["closed"] is False
    assert gui._status_word.get() == "混"


def test_confirm_buttons_do_not_overlap_original(gui_app):
    _app, gui = gui_app
    press(gui._close_button)
    gui._root.update()

    def rect(w):
        return (w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height())

    def overlap(a, b):
        return not (a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])

    orig = rect(gui._close_button)
    assert not overlap(rect(gui._confirm_ok), orig)
    assert not overlap(rect(gui._confirm_cancel), orig)


def test_touch_right_after_confirm_does_not_hit_buttons_behind(gui_app):
    app, gui = gui_app
    clock = _Clock()
    gui._clock = clock
    for _ in range(10):
        app._handle_entry()
    for target in ("cancel", "ok"):
        press(gui._close_button)
        clock.now += 10  # 開いた直後の猶予は無関係（猶予は閉じた直後のみ）
        before = app.state_snapshot()["current"]
        press(gui._confirm_cancel if target == "cancel" else gui._confirm_ok)
        # 確認表示が消えた直後の素早い2度押し（背後の ＋/－ 位置）
        press(gui._current_plus)
        assert app.state_snapshot()["current"] == before, target
        press(gui._current_minus)
        assert app.state_snapshot()["current"] == before, target
        # 無視した押下では色も変わらない
        assert gui._current_plus.cget("bg") == "#4FC3F7"
        # 猶予が過ぎれば普通に押せる
        clock.now += 1.0
        press(gui._current_plus)
        assert app.state_snapshot()["current"] == before + 1
        press(gui._current_minus)
        if target == "ok":
            app.set_closed(False)


def test_normal_rapid_taps_are_not_throttled(gui_app):
    app, gui = gui_app
    gui._clock = _Clock()
    for _ in range(5):
        press(gui._current_plus)
    assert app.state_snapshot()["current"] == 5
