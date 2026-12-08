"""Opt-in integration against a disposable schema on the Neon rehearsal branch."""

import concurrent.futures
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg import sql

from garmin_coach import client as garmin_client
from garmin_coach.web import access, postgres, settings, store, tracking
from garmin_coach.web.app import create_app


@pytest.fixture
def database(monkeypatch):
    path = os.environ.get("COACH_PG_TEST_ENV")
    if not path:
        pytest.skip("Set COACH_PG_TEST_ENV to the rehearsal branch's private env file")
    env = dotenv_values(path)
    assert env.get("NEON_BRANCH") == "migration-rehearsal"
    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED", "GARMIN_ENCRYPTION_KEY"):
        monkeypatch.setenv(name, env[name])
    schema = "test_" + uuid4().hex
    monkeypatch.setenv("COACH_DB_SCHEMA", schema)
    postgres.initialize()
    yield
    with closing(postgres.Connection(direct=True)) as db, db:
        db.raw.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_atomic_tracking_retries_conflicts_and_concurrent_rotation(database):
    body = tracking.Write(
        revision=0,
        mutationId=uuid4(),
        data={
            "name": "Synthetic press",
            "date": "2026-06-17",
            "status": "completed",
            "templateId": "upper-a",
            "rotationPosition": 0,
            "exercises": [
                {
                    "id": "press",
                    "name": "Synthetic press",
                    "sets": [{"id": "one", "weight": 20, "reps": 10, "done": True}],
                }
            ],
        },
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: tracking.write("workout", "synthetic", body), range(3)))
    assert results[0] == results[1] == results[2]
    assert tracking.read_all()["position"] == 1
    with pytest.raises(Exception) as conflict:
        tracking.write("workout", "synthetic", body.model_copy(update={"mutationId": uuid4()}))
    assert conflict.value.status_code == 409


def test_chat_order_sequence_and_cascade(database):
    store.ensure_conversation("first", "First")
    store.ensure_conversation("second", "Second")
    for text in ("one", "two", "three"):
        store.append_message("first", "user", text)
    assert [m["text"] for m in store.get_conversation("first")["messages"]] == [
        "one",
        "two",
        "three",
    ]
    assert store.list_conversations()[0]["id"] == "first"
    assert store.delete_conversation("first")
    with closing(store._connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_trusted_device_survives_app_restart_and_link_is_single_use(database, monkeypatch):
    monkeypatch.setenv("COACH_ORIGIN", "https://coach.example.test")
    monkeypatch.delenv("GARMIN_COACH_ENV", raising=False)
    token = access.issue_setup_link()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: access.exchange_link(token), range(3)))
    sessions = [session for session in results if session is not None]
    assert len(sessions) == 1
    for _ in range(2):
        with TestClient(create_app(), base_url="https://coach.example.test") as app:
            assert app.get("/api/tracking").status_code == 401
            app.cookies.set("coach_session", sessions[0])
            assert app.get("/api/auth/session").status_code == 200
            assert app.get("/api/tracking").status_code == 200
            assert app.put("/api/tracking/weight/2026-06-17", json={}).status_code == 403
    access.revoke_session(sessions[0])
    assert not access.valid_session(sessions[0])


def test_encrypted_assets_context_and_stale_refresh_protection(database, monkeypatch):
    revision = postgres.write_asset("private/athlete.md", b"Synthetic private athlete")
    assert settings.athlete_context() == "Synthetic private athlete"
    postgres.write_asset("private/training/winter.md", b"Synthetic training plan")
    assert settings.current_plan() == ("winter", "Synthetic training plan")
    with closing(postgres.Connection()) as db:
        encrypted = bytes(
            db.execute(
                "SELECT ciphertext FROM private_assets WHERE path=?", ("private/athlete.md",)
            ).fetchone()[0]
        )
    assert b"Synthetic private athlete" not in encrypted
    postgres.write_asset("private/athlete.md", b"New context", revision)
    with pytest.raises(RuntimeError, match="session changed"):
        postgres.write_asset("private/athlete.md", b"Stale context", revision)
    monkeypatch.setenv("GARMIN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        postgres.read_asset("private/athlete.md")


def test_garmin_refresh_is_saved_encrypted_and_reloaded_after_restart(database, monkeypatch):
    class FakeTransport:
        def __init__(self):
            self.value = ""

        def dumps(self):
            return json.dumps({"synthetic": self.value})

    class FakeGarmin:
        def __init__(self):
            self.client = FakeTransport()

        def login(self, path):
            # Exercise the actual temporary-file restore and replacement dump callback.
            self.client.value = json.loads((Path(path) / "garmin_tokens.json").read_text())[
                "synthetic"
            ]

    monkeypatch.setattr(garmin_client, "Garmin", FakeGarmin)
    postgres.write_asset("garmin/garmin_tokens.json", b'{"synthetic": "original"}')
    first = garmin_client.GarminClient.from_saved_tokens()
    first._api.client.value = "refreshed"
    first._api.client.dump("ignored-ephemeral-path")
    first.persist_tokens()
    restarted = garmin_client.GarminClient.from_saved_tokens()
    assert restarted._api.client.value == "refreshed"
    assert (
        json.loads(postgres.read_asset("garmin/garmin_tokens.json")[0])["synthetic"] == "refreshed"
    )


def test_render_fails_closed_without_persistent_storage(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="persistent DATABASE_URL"):
        create_app()
