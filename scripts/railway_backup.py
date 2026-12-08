"""Operator backup: online SQLite snapshots, encrypted before leaving Railway.

Requires cryptography locally and remotely. No plaintext backup is retained locally.
The private key must be stored separately from the encrypted archive.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import shlex
import sqlite3
import subprocess
import tarfile
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"GARMIN-BACKUP-1\n"


def encrypt_archive(plaintext: bytes, public_pem: bytes) -> bytes:
    key, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    public = serialization.load_pem_public_key(public_pem)
    assert isinstance(public, rsa.RSAPublicKey)
    wrapped = public.encrypt(
        key,
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return (
        MAGIC
        + len(wrapped).to_bytes(2, "big")
        + wrapped
        + nonce
        + AESGCM(key).encrypt(nonce, plaintext, MAGIC)
    )


def database_manifest(path: Path) -> dict[str, Any]:
    """Hash every stored value, including IDs, revisions and autoincrement state."""
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchall()
        if integrity != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite foreign key check failed")
        tables = {}
        for (table,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ):
            quoted = '"' + table.replace('"', '""') + '"'
            rows = sorted(
                json.dumps(row, ensure_ascii=True, default=lambda b: {"bytes": b.hex()})
                for row in db.execute(f"SELECT * FROM {quoted}")
            )
            tables[table] = {
                "rows": len(rows),
                "sha256": hashlib.sha256("\n".join(rows).encode()).hexdigest(),
            }
        schema = db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        return {
            "tables": tables,
            "schema_sha256": hashlib.sha256(json.dumps(schema).encode()).hexdigest(),
            "user_version": db.execute("PRAGMA user_version").fetchone()[0],
        }


def remote_backup(public_pem: bytes) -> None:
    """Run only in the production container. Never modify production databases."""
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="garmin-backup-") as temporary:
        root = Path(temporary)
        data = Path(os.environ["GARMIN_COACH_DATA"])
        db_manifest = {}
        for name in ("tracking.db", "chat.db", "auth.db"):
            source = data / name
            if not source.is_file():
                raise ValueError(f"Required database missing: {name}")
            dest = root / "data/coach" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(dest)) as target:
                    src.backup(target)
            db_manifest[dest.relative_to(root).as_posix()] = database_manifest(dest)

        import shutil

        for variable, destination in (
            ("GARMINTOKENS", "data/garmin"),
            ("GARMIN_COACH_PROFILE", "data/private/athlete.md"),
            ("GARMIN_COACH_PLAN_DIR", "data/private/training"),
            ("GARMIN_COACH_TEMPLATES", "data/private/tracking-templates.json"),
        ):
            source = Path(os.environ[variable])
            dest = root / destination
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, dest)
            else:
                shutil.copy2(source, dest)
        # Retain historical recovery files and the exact source needed to restore.
        if Path("/data/backups").is_dir():
            shutil.copytree("/data/backups", root / "data/historical-backups")
        import garmin_coach

        shutil.copytree(
            Path(garmin_coach.__file__).parent,
            root / "application/garmin_coach",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for name in ("pyproject.toml", "Dockerfile"):
            if Path("/app", name).is_file():
                shutil.copy2(Path("/app", name), root / "application" / name)
        # Secrets remain inside the encrypted archive; never print their values.
        configuration = {
            k: v
            for k, v in os.environ.items()
            if k.startswith(("GARMIN_", "GROQ_", "COACH_", "WEATHER_")) or k == "GARMINTOKENS"
        }
        (root / "runtime-config.json").write_text(json.dumps(configuration))
        files = {
            p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }
        manifest = {
            "version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "deployment": os.environ.get("RAILWAY_DEPLOYMENT_ID"),
            "consistency": (
                "Each SQLite database is an online-consistent snapshot; writes remain enabled."
            ),
            "databases": db_manifest,
            "files": files,
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2))
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    tar.add(path, arcname=path.relative_to(root), recursive=False)
        payload = encrypt_archive(archive.getvalue(), public_pem)
        print("BEGIN_GARMIN_ENCRYPTED_BACKUP")
        print(base64.b64encode(payload).decode())
        print("END_GARMIN_ENCRYPTED_BACKUP")


def decrypt_archive(archive_path: Path, key_path: Path) -> bytes:
    payload = archive_path.read_bytes()
    if not payload.startswith(MAGIC):
        raise ValueError("Unrecognized archive")
    offset = len(MAGIC)
    size = int.from_bytes(payload[offset : offset + 2], "big")
    offset += 2
    private = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    assert isinstance(private, rsa.RSAPrivateKey)
    key = private.decrypt(
        payload[offset : offset + size],
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    offset += size
    return AESGCM(key).decrypt(payload[offset : offset + 12], payload[offset + 12 :], MAGIC)


def verify(archive_path: Path, key_path: Path) -> dict[str, Any]:
    """Decrypt into disposable storage, restore all DBs, compare full contents."""
    plaintext = decrypt_archive(archive_path, key_path)
    with tempfile.TemporaryDirectory(prefix="garmin-restore-") as temporary:
        root = Path(temporary)
        with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tar:
            tar.extractall(root, filter="data")
        manifest = json.loads((root / "manifest.json").read_text())
        for relative, digest in manifest["files"].items():
            if hashlib.sha256((root / relative).read_bytes()).hexdigest() != digest:
                raise ValueError("File checksum mismatch")
        for relative, expected in manifest["databases"].items():
            source = root / relative
            restored = root / (source.name + ".restored")
            with closing(sqlite3.connect(source)) as src:
                with closing(sqlite3.connect(restored)) as dest:
                    src.backup(dest)
            if database_manifest(restored) != expected:
                raise ValueError("Restored database contents differ")
        # Exercise deployed readers against restored snapshots, without contacting providers.
        config = json.loads((root / "runtime-config.json").read_text())
        env = dict(os.environ)
        env.update(config)
        for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED", "DIRECT_DATABASE_URL", "RENDER"):
            env.pop(name, None)
        env.update(
            {
                "PYTHONPATH": str(root / "application"),
                "GARMIN_COACH_DATA": str(root / "data/coach"),
                "GARMIN_COACH_PROFILE": str(root / "data/private/athlete.md"),
                "GARMIN_COACH_PLAN_DIR": str(root / "data/private/training"),
                "GARMIN_COACH_TEMPLATES": str(root / "data/private/tracking-templates.json"),
                "GARMINTOKENS": str(root / "data/garmin"),
            }
        )
        probe = (
            "from garmin_coach.web import store, tracking, access, settings; "
            "records=tracking.read_all(); "
            "chats=store.list_conversations(); "
            "assert all(store.get_conversation(c['id']) is not None for c in chats); "
            "assert not access.valid_session('x'*43); "
            "assert settings.athlete_context(); "
            "print('Restored application readers passed')"
        )
        completed = subprocess.run(
            [os.sys.executable, "-c", probe], env=env, cwd=root, capture_output=True, text=True
        )
        if completed.returncode:
            # Tracebacks may contain private values; do not echo them into operator logs.
            raise ValueError("Restored application reader check failed")
    return {
        "created_at": manifest["created_at"],
        "deployment": manifest["deployment"],
        "files_verified": len(manifest["files"]),
        "databases": manifest["databases"],
        "checks": [
            "AES-GCM authentication",
            "all file SHA-256 checksums",
            "SQLite restore",
            "integrity and foreign keys",
            "all table values and schema",
            "deployed readers",
        ],
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--railway", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--service")
    parser.add_argument("--environment", default="production")
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if not args.verify_only:
        if not all((args.railway, args.project, args.service)):
            parser.error("Backup requires --railway, --project and --service")
        if not args.key.exists():
            private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
            with args.key.open("xb") as handle:
                handle.write(
                    private.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    )
                )
        private = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
        public = private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        source = Path(__file__).read_text().split("\ndef main()")[0]
        source += "\nremote_backup(" + repr(public) + ")\n"
        # Only public source and the public encryption key are sent in the SSH command.
        command = "python -c " + shlex.quote(source)
        result = subprocess.run(
            [
                str(args.railway),
                "ssh",
                "-p",
                args.project,
                "-s",
                args.service,
                "-e",
                args.environment,
                "--",
                command,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode or "BEGIN_GARMIN_ENCRYPTED_BACKUP\n" not in result.stdout:
            args.output.with_suffix(".diagnostic.txt").write_text(result.stderr + result.stdout)
            raise RuntimeError("Railway backup failed; no plaintext or credentials logged")
        encoded = result.stdout.split("BEGIN_GARMIN_ENCRYPTED_BACKUP\n", 1)[1]
        encoded = encoded.split("\nEND_GARMIN_ENCRYPTED_BACKUP", 1)[0]
        with args.output.open("xb") as handle:
            handle.write(base64.b64decode(encoded, validate=True))
    report = verify(args.output, args.key)
    report_path = args.output.with_suffix(".verification.json")
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
