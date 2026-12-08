"""Synthetic recovery checks; no Railway, Garmin or AI network requests."""

import base64
import importlib.util
from contextlib import closing
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from garmin_coach.web import access, store, tracking

SPEC = importlib.util.spec_from_file_location(
    "railway_backup", Path(__file__).parents[1] / "scripts/railway_backup.py"
)
assert SPEC and SPEC.loader
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)


@pytest.fixture
def recovery(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GARMIN_COACH_DATA", str(tmp_path / "live"))
    monkeypatch.setenv("GARMIN_COACH_TEMPLATES", str(tmp_path / "templates.json"))
    monkeypatch.setenv("GARMIN_COACH_PROFILE", str(tmp_path / "athlete.md"))
    monkeypatch.setenv("GARMIN_COACH_PLAN_DIR", str(tmp_path / "training"))
    monkeypatch.setenv("GARMINTOKENS", str(tmp_path / "garmin"))
    (tmp_path / "templates.json").write_text("[]")
    (tmp_path / "athlete.md").write_text("Synthetic athlete")
    (tmp_path / "training").mkdir()
    (tmp_path / "training/sessions.json").write_text("[]")
    (tmp_path / "garmin").mkdir()
    (tmp_path / "garmin/garmin_tokens.json").write_text('{"synthetic":"not-a-token"}')
    tracking.read_all()
    with closing(tracking._connect()) as conn, conn:
        conn.execute(
            "INSERT INTO records VALUES (?,?,?,?,?)",
            ("weight", "2026-06-17", 7, '{"pounds":175.5}', "2026-06-17T12:00:00Z"),
        )
    store.ensure_conversation("synthetic-chat", "Synthetic question")
    store.append_message("synthetic-chat", "user", "First message")
    store.append_message("synthetic-chat", "assistant", "Second message")
    access.exchange_link(access.issue_setup_link())
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = tmp_path / "key.pem"
    key.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    old_umask = backup.os.umask(0o077)
    try:
        backup.remote_backup(public)
    finally:
        backup.os.umask(old_umask)
    output = capsys.readouterr().out
    archive = tmp_path / "backup.enc"
    archive.write_bytes(base64.b64decode(output.splitlines()[1]))
    return archive, key, tmp_path


def test_encrypted_backup_restores_all_stores_and_keeps_live_data(recovery):
    archive, key, root = recovery
    before = {
        name: backup.database_manifest(root / "live" / name)
        for name in ("tracking.db", "chat.db", "auth.db")
    }
    report = backup.verify(archive, key)
    for name, expected in before.items():
        assert report["databases"][f"data/coach/{name}"] == expected
        assert backup.database_manifest(root / "live" / name) == expected
    assert report["databases"]["data/coach/tracking.db"]["tables"]["records"]["rows"] == 1
    assert report["databases"]["data/coach/chat.db"]["tables"]["messages"]["rows"] == 2
    assert report["databases"]["data/coach/auth.db"]["tables"]["device_sessions"]["rows"] == 1
    assert b"Synthetic question" not in archive.read_bytes()
    assert b"not-a-token" not in archive.read_bytes()


def test_modified_encrypted_archive_is_rejected(recovery):
    archive, key, _ = recovery
    payload = bytearray(archive.read_bytes())
    payload[-1] ^= 1
    archive.write_bytes(payload)
    with pytest.raises(InvalidTag):
        backup.verify(archive, key)


def test_wrong_recovery_key_is_rejected(recovery):
    archive, key, _ = recovery
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key.write_bytes(
        other.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    with pytest.raises(ValueError):
        backup.verify(archive, key)
