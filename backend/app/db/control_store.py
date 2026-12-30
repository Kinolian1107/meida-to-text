"""Switches the user flips from the web UI, kept in `app_meta` so they survive restarts."""

from __future__ import annotations

from datetime import datetime, timezone

from app.db.sqlite_store import SQLiteStore

# Stage label of a job parked because speech recognition is switched off.
# Also how those jobs are found again, so it works across restarts and workers.
WAITING_ASR_STAGE = "等音訊辨識開啟"

_PREFIX = "control."


class ControlStore:
    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    def _is_on(self, name: str) -> bool:
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_meta WHERE key = ?", (_PREFIX + name,)
            ).fetchone()
        return row is None or row["value"] == "1"

    def _set(self, name: str, is_on: bool) -> None:
        with self.store._lock, self.store.connect() as conn:
            conn.execute(
                "INSERT INTO app_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_PREFIX + name, "1" if is_on else "0"),
            )

    @property
    def schedule_enabled(self) -> bool:
        """Whether subscribed channels are checked on the timer."""
        return self._is_on("schedule")

    def set_schedule_enabled(self, is_on: bool) -> None:
        self._set("schedule", is_on)

    @property
    def asr_enabled(self) -> bool:
        """Whether a job may start the speech recognition model (WhisperX)."""
        return self._is_on("asr")

    def set_asr_enabled(self, is_on: bool) -> None:
        self._set("asr", is_on)

    @property
    def vision_enabled(self) -> bool:
        """Whether a job may load the frame description model (llama-server)."""
        return self._is_on("vision")

    def set_vision_enabled(self, is_on: bool) -> None:
        self._set("vision", is_on)

    def waiting_for_asr(self) -> list[str]:
        """Parked videos, oldest first."""
        with self.store.connect() as conn:
            rows = conn.execute(
                "SELECT video_id FROM jobs WHERE status = 'pending' AND stage_label = ? "
                "ORDER BY created_at ASC",
                (WAITING_ASR_STAGE,),
            ).fetchall()
        return [r["video_id"] for r in rows]

    def release_waiting_for_asr(self) -> list[str]:
        """Mark parked jobs as queued again and return their videos for enqueueing."""
        with self.store._lock, self.store.connect() as conn:
            rows = conn.execute(
                "SELECT video_id FROM jobs WHERE status = 'pending' AND stage_label = ? "
                "ORDER BY created_at ASC",
                (WAITING_ASR_STAGE,),
            ).fetchall()
            conn.execute(
                "UPDATE jobs SET stage_label = '排隊中', updated_at = ? "
                "WHERE status = 'pending' AND stage_label = ?",
                (datetime.now(timezone.utc).isoformat(), WAITING_ASR_STAGE),
            )
        return [r["video_id"] for r in rows]
