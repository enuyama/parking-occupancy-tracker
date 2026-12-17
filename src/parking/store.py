from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .models import OccupancyStatus, State

logger = logging.getLogger(__name__)


class Store:
    """現在台数・ステータスを JSON ファイル 1 枚に保存するシンプルなストア。

    フォーマット:
        {
            "current_count": 12,
            "status": "CROWDED",
            "updated_at": "2026-05-18T07:34:21.123456+00:00",
            "full_at": 100,
            "crowded_at": 80,
            "config_full_at": 100,
            "config_crowded_at": 80,
            "closed": false
        }

    full_at / crowded_at は GUI から調整される満車・混雑閾値。後方互換のため、
    キーが無い旧フォーマットも復元できる（その場合 State.full_at /
    State.crowded_at は None）。

    config_full_at / config_crowded_at は保存時点の config.toml 側の閾値で、
    config 編集の検出に使う（旧フォーマットではキー無し=None）。

    closed は手動の「閉」フラグ（status=台数からの判定、とは独立）。キーが無い
    旧フォーマット・bool 以外の値は False 扱い。

    履歴は logging モジュール経由で parking.log に残るのでここでは持たない。
    書き込みは tempfile + os.replace で原子的に行う（電源断時の半端書き込み防止）。
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise OSError(
                f"状態ファイルの保存先ディレクトリ {self._path.parent} を作成できません: {e}"
            ) from e
        logger.debug("Store 初期化: state_file=%s", self._path)

    def restore(self) -> State | None:
        if not self._path.exists():
            logger.info("状態ファイル %s が無いため、新規（0台）で開始します。", self._path)
            return None
        try:
            with self._path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            logger.error(
                "状態ファイル %s が JSON として壊れています: %s。0台で初期化します。"
                "（必要なら手で削除/修正してください）",
                self._path,
                e,
            )
            return None
        except (OSError, UnicodeDecodeError) as e:
            logger.error("状態ファイル %s を読めません: %s。0台で初期化します。", self._path, e)
            return None

        if not isinstance(data, dict):
            logger.error(
                "状態ファイル %s の内容が JSON オブジェクトではありません（中身: %r）。0台で初期化します。",
                self._path,
                data,
            )
            return None

        try:
            # full_at / crowded_at は後方互換: キーが無ければ None（呼び出し側が
            # config 値を採用）。キーがあれば int 化し、不正な型なら既存の
            # 不正データ扱いに合流する。
            raw_full_at = data.get("full_at")
            full_at = None if raw_full_at is None else int(raw_full_at)
            raw_crowded_at = data.get("crowded_at")
            crowded_at = None if raw_crowded_at is None else int(raw_crowded_at)
            state = State(
                current_count=int(data["current_count"]),
                status=OccupancyStatus(data["status"]),
                updated_at=datetime.fromisoformat(data["updated_at"]),
                full_at=full_at,
                crowded_at=crowded_at,
                config_full_at=self._optional_int(data, "config_full_at"),
                config_crowded_at=self._optional_int(data, "config_crowded_at"),
                closed=self._optional_bool(data, "closed"),
            )
        except (KeyError, ValueError, TypeError) as e:
            logger.error(
                "状態ファイル %s の内容が不正です: %s（中身: %r）。0台で初期化します。",
                self._path,
                e,
                data,
            )
            return None
        logger.debug("状態ファイル復元: %r", state)
        return state

    def _optional_int(self, data: dict, key: str) -> int | None:
        """補助キーの読み取り。不正な型・値は None 扱いにして起動を妨げない。"""
        raw = data.get(key)
        if raw is None:
            return None
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        logger.warning(
            "状態ファイル %s の %s が不正です（%r）。無視します（旧フォーマット扱い）。",
            self._path,
            key,
            raw,
        )
        return None

    def _optional_bool(self, data: dict, key: str) -> bool:
        """bool の補助キー。キー無しは False、bool 以外は警告して False（台数復元は続ける）。"""
        raw = data.get(key)
        if raw is None:
            return False
        if isinstance(raw, bool):
            return raw
        logger.warning(
            "状態ファイル %s の %s が bool ではありません（%r）。False として扱います。",
            self._path,
            key,
            raw,
        )
        return False

    def save_state(
        self,
        current_count: int,
        status: OccupancyStatus,
        full_at: int,
        crowded_at: int,
        config_full_at: int | None = None,
        config_crowded_at: int | None = None,
        closed: bool = False,
    ) -> None:
        payload = {
            "current_count": current_count,
            "status": status.value,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "full_at": full_at,
            "crowded_at": crowded_at,
            "closed": bool(closed),
        }
        if config_full_at is not None and config_crowded_at is not None:
            payload["config_full_at"] = config_full_at
            payload["config_crowded_at"] = config_crowded_at
        # 原子的書き込み: 同一ディレクトリに tempfile を作って os.replace
        dirpath = self._path.parent
        try:
            fd, tmp_path = tempfile.mkstemp(
                prefix=".state-", suffix=".tmp", dir=str(dirpath)
            )
        except OSError as e:
            logger.error("状態ファイルの一時ファイルを作成できません（dir=%s）: %s", dirpath, e)
            raise
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp_path, self._path)
        except OSError as e:
            logger.error("状態ファイル %s への保存に失敗: %s", self._path, e)
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        logger.debug(
            "状態保存: current=%d status=%s full_at=%d crowded_at=%d -> %s",
            current_count,
            status.value,
            full_at,
            crowded_at,
            self._path,
        )

    def close(self) -> None:
        # ファイルベースなので明示的な close は不要。互換のためメソッドだけ残す。
        return None
