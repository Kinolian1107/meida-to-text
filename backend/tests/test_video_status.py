from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import videos
from app.config import Settings
from app.db.sqlite_store import SQLiteStore
from app.db.subscription_store import SubscriptionStore


@pytest.mark.parametrize("source_url", ["https://youtu.be/aaaaaaaaaaa", None])
def test_status_exposes_source_url(tmp_path: Path, source_url: str | None):
    store = SQLiteStore(tmp_path / "t.db")
    video_id = store.create_video(
        filename="a", media_type="video", source_type="youtube", source_url=source_url
    )
    app = FastAPI()
    app.include_router(videos.router)
    app.state.settings = Settings(data_dir=tmp_path)
    app.state.store = store
    app.state.worker = None
    app.state.sub_store = SubscriptionStore(store)

    body = TestClient(app).get(f"/api/videos/{video_id}/status").json()

    assert body["source_url"] == source_url
