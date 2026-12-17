from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class OccupancyStatus(str, Enum):
    FULL = "FULL"
    CROWDED = "CROWDED"
    EMPTY = "EMPTY"


@dataclass(frozen=True)
class State:
    current_count: int
    status: OccupancyStatus
    updated_at: datetime
    # GUI から実行中に調整される満車閾値。旧フォーマットの JSON には
    # キーが無いため、その場合は None（呼び出し側が config 値を採用する）。
    full_at: int | None = None
    # GUI から実行中に調整される混雑閾値。full_at と同様、旧フォーマットの
    # JSON にはキーが無いため、その場合は None（呼び出し側が config 値を採用する）。
    crowded_at: int | None = None
    # 保存時点の config.toml 側の閾値。復元時に現在の config 値と比べ、
    # config が編集されたかを判定するために使う。旧フォーマットでは None。
    config_full_at: int | None = None
    config_crowded_at: int | None = None
    # 手動の「閉」フラグ。台数から計算する status とは独立。旧フォーマットでは False。
    closed: bool = False


# 外部（GUI・将来のサイネージ出力）へ見せる状態の「閉」を表す値。
DISPLAY_CLOSED = "CLOSED"


def display_status(status: OccupancyStatus | str, closed: bool) -> str:
    """外に見せる状態。closed なら "CLOSED"、そうでなければ FULL/CROWDED/EMPTY の値。"""
    if closed:
        return DISPLAY_CLOSED
    return status.value if isinstance(status, OccupancyStatus) else str(status)
