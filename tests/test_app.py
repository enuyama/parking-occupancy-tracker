from __future__ import annotations

from pathlib import Path

from parking.app import Application
from parking.models import OccupancyStatus

CONFIG_TEMPLATE = """
[parking]
total_spaces = 100

[thresholds]
crowded_at = 80
full_at    = 100

[receiver]
type = "dummy"

[storage]
state_file = "{state_file}"

[logging]
level = "INFO"
file  = "{log_file}"
"""


def write_app_config(tmp_path: Path) -> Path:
    state_file = tmp_path / "state.json"
    log_file = tmp_path / "parking.log"
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        CONFIG_TEMPLATE.format(state_file=state_file, log_file=log_file),
        encoding="utf-8",
    )
    return cfg


def test_entry_exit_wiring_updates_counter_and_store(tmp_path):
    app = Application(write_app_config(tmp_path))
    app._handle_entry()
    app._handle_entry()
    app._handle_exit()
    assert app.counter.current == 1

    # store にも反映されている
    restored = app.store.restore()
    assert restored is not None
    assert restored.current_count == 1


def test_out_of_range_exit_does_not_go_negative(tmp_path):
    app = Application(write_app_config(tmp_path))
    app._handle_exit()  # 0 からの出庫は拒否
    assert app.counter.current == 0
    restored = app.store.restore()
    assert restored is not None
    assert restored.current_count == 0


def test_state_persists_across_restart(tmp_path):
    cfg = write_app_config(tmp_path)
    app1 = Application(cfg)
    for _ in range(5):
        app1._handle_entry()
    assert app1.counter.current == 5
    app1.store.close()

    # 別インスタンス = 再起動相当
    app2 = Application(cfg)
    assert app2.counter.current == 5


def test_status_reflected_in_snapshot(tmp_path):
    app = Application(write_app_config(tmp_path))
    for _ in range(80):
        app._handle_entry()
    snap = app._state_snapshot()
    assert snap["current"] == 80
    assert snap["occupancy"] == OccupancyStatus.CROWDED.value
    assert snap["total"] == 100


def _write_cfg(tmp_path, crowded, full):
    cfg = write_app_config(tmp_path)
    text = cfg.read_text(encoding="utf-8")
    text = text.replace("crowded_at = 80", f"crowded_at = {crowded}").replace(
        "full_at    = 100", f"full_at    = {full}"
    )
    cfg.write_text(text, encoding="utf-8")
    return cfg


def test_config_threshold_edit_overrides_saved_gui_values(tmp_path):
    cfg = _write_cfg(tmp_path, 80, 100)
    app = Application(cfg)
    app._handle_entry()
    app.adjust_full_at(-10)  # GUI 調整: 90
    assert app.counter.full_at == 90

    # config.toml を編集して再起動 -> config 値を採用、台数は維持
    _write_cfg(tmp_path, 60, 95)
    app2 = Application(cfg)
    assert (app2.counter.crowded_at, app2.counter.full_at) == (60, 95)
    assert app2.counter.current == 1
    # 新しい config 値が保存され、次の再起動では GUI 調整値が生きる
    app2.adjust_full_at(-5)
    app3 = Application(cfg)
    assert app3.counter.full_at == 90


def test_unchanged_config_restores_gui_thresholds(tmp_path):
    cfg = _write_cfg(tmp_path, 80, 100)
    app = Application(cfg)
    app.adjust_full_at(-10)
    app2 = Application(cfg)
    assert app2.counter.full_at == 90


def test_legacy_state_without_config_keys_keeps_gui_thresholds(tmp_path):
    import json

    cfg = _write_cfg(tmp_path, 80, 100)
    app = Application(cfg)
    app.adjust_full_at(-10)
    sf = tmp_path / "state.json"
    d = json.loads(sf.read_text(encoding="utf-8"))
    d.pop("config_full_at")
    d.pop("config_crowded_at")
    sf.write_text(json.dumps(d), encoding="utf-8")
    _write_cfg(tmp_path, 60, 95)
    app2 = Application(cfg)
    assert app2.counter.full_at == 90  # 旧フォーマットは従来どおり
    # 次回保存から新キーが付く
    assert json.loads(sf.read_text(encoding="utf-8"))["config_full_at"] == 95


def test_every_save_path_writes_config_keys(tmp_path):
    import json

    cfg = _write_cfg(tmp_path, 80, 100)
    app = Application(cfg)
    sf = tmp_path / "state.json"

    def keys():
        d = json.loads(sf.read_text(encoding="utf-8"))
        sf.write_text(json.dumps({k: v for k, v in d.items() if not k.startswith("config_")}))
        return d.get("config_full_at"), d.get("config_crowded_at")

    assert keys() == (100, 80)  # 起動時
    app._handle_entry()
    assert keys() == (100, 80)
    app.adjust_current(1)
    assert keys() == (100, 80)
    app.adjust_full_at(-1)
    assert keys() == (100, 80)
    app.adjust_crowded_at(-1)
    assert keys() == (100, 80)


# ----- 閉（手動） ----------------------------------------------------------
import json  # noqa: E402


def test_set_closed_and_release(tmp_path):
    app = Application(write_app_config(tmp_path))
    assert app.set_closed(True) is True
    assert app.set_closed(True) is False  # 同じ値は何もしない
    snap = app.state_snapshot()
    assert snap["closed"] is True
    assert snap["display_status"] == "CLOSED"
    assert snap["occupancy"] == OccupancyStatus.EMPTY.value  # 台数判定は変えない
    assert app.set_closed(False) is True
    assert app.state_snapshot()["display_status"] == "EMPTY"


def test_closed_log_only_on_change(tmp_path):
    import logging

    app = Application(write_app_config(tmp_path))
    records: list[str] = []

    class _H(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    h = _H(level=logging.INFO)
    lg = logging.getLogger("parking.app")
    lg.addHandler(h)
    try:
        app.set_closed(True)
        app.set_closed(True)
        app.set_closed(False)
    finally:
        lg.removeHandler(h)
    assert records == ["手動操作: 閉に切り替え", "手動操作: 閉を解除 status=EMPTY"]


def test_closed_persists_across_restart(tmp_path):
    cfg = write_app_config(tmp_path)
    app1 = Application(cfg)
    for _ in range(3):
        app1._handle_entry()
    app1.set_closed(True)
    app2 = Application(cfg)
    assert app2.state_snapshot()["closed"] is True
    assert app2.counter.current == 3


def test_closed_survives_count_and_threshold_updates(tmp_path):
    cfg = write_app_config(tmp_path)
    app = Application(cfg)
    app.set_closed(True)
    app._handle_entry()
    app.adjust_current(+2)
    app.adjust_full_at(-1)
    app.adjust_crowded_at(-1)
    app.reset_current()
    app._handle_entry()
    data = json.loads(Path(app.cfg.storage.state_file).read_text(encoding="utf-8"))
    assert data["closed"] is True
    assert data["full_at"] == 99 and data["crowded_at"] == 79
    assert data["config_full_at"] == 100 and data["config_crowded_at"] == 80
    assert data["current_count"] == 1


def test_closing_keeps_counts_and_thresholds_in_file(tmp_path):
    app = Application(write_app_config(tmp_path))
    app.adjust_full_at(-5)
    for _ in range(4):
        app._handle_entry()
    app.set_closed(True)
    data = json.loads(Path(app.cfg.storage.state_file).read_text(encoding="utf-8"))
    assert data["current_count"] == 4
    assert data["full_at"] == 95
    assert data["status"] == "EMPTY"  # status は台数からの判定のまま
    assert data["config_full_at"] == 100


def test_entries_exits_work_while_closed_and_release_shows_count_status(tmp_path):
    app = Application(write_app_config(tmp_path))
    app.set_closed(True)
    for _ in range(85):
        app._handle_entry()
    app._handle_exit()
    snap = app.state_snapshot()
    assert snap["current"] == 84
    assert snap["display_status"] == "CLOSED"
    assert snap["occupancy"] == "CROWDED"
    app.set_closed(False)
    assert app.state_snapshot()["display_status"] == "CROWDED"


def test_closed_with_threshold_change_then_release(tmp_path):
    app = Application(write_app_config(tmp_path))
    for _ in range(50):
        app._handle_entry()
    app.set_closed(True)
    app.adjust_crowded_at(-31)  # crowded_at=49 -> 50台は CROWDED
    assert app.state_snapshot()["display_status"] == "CLOSED"
    app.set_closed(False)
    assert app.state_snapshot()["display_status"] == "CROWDED"
