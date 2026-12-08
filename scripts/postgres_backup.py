"""Encrypted pg_dump exports, verified by restoring into a disposable database.

Credentials are passed through the process environment, never command arguments.
The existing application schema is read only; restore verification creates and
drops only a new database named coach_restore_<random> on the same Neon branch.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import tarfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from cryptography.hazmat.primitives import serialization
from dotenv import load_dotenv
from psycopg import sql
from railway_backup import decrypt_archive, encrypt_archive

from garmin_coach.web import postgres


def direct_url() -> str:
    return os.environ.get("DATABASE_URL_UNPOOLED") or os.environ["DATABASE_URL"]


def tool_env(url: str, database: str | None = None) -> dict[str, str]:
    parsed = urlsplit(url)
    env = dict(os.environ)
    env.update(
        {
            "PGHOST": parsed.hostname or "",
            "PGPORT": str(parsed.port or 5432),
            "PGUSER": unquote(parsed.username or ""),
            "PGPASSWORD": unquote(parsed.password or ""),
            "PGDATABASE": database or unquote(parsed.path.lstrip("/")),
            "PGCONNECT_TIMEOUT": "20",
        }
    )
    options = parse_qs(parsed.query)
    for query, variable in (("sslmode", "PGSSLMODE"), ("channel_binding", "PGCHANNELBINDING")):
        if query in options:
            env[variable] = options[query][0]
    return env


def manifest(db: psycopg.Connection[Any], schema: str) -> dict[str, Any]:
    tables = db.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname=%s ORDER BY tablename", (schema,)
    ).fetchall()
    result = {}
    for (table,) in tables:
        rows = db.execute(
            sql.SQL("SELECT * FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(table))
        ).fetchall()
        encoded = sorted(
            json.dumps(row, default=lambda value: {"bytes": bytes(value).hex()}) for row in rows
        )
        result[table] = {
            "rows": len(rows),
            "sha256": hashlib.sha256("\n".join(encoded).encode()).hexdigest(),
        }
    return result


def snapshot(bin_dir: Path) -> tuple[bytes, dict[str, Any]]:
    schema = postgres.schema_name()
    with closing(psycopg.connect(direct_url())) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot_id = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        expected = manifest(db, schema)
        if not expected:
            raise RuntimeError("No application schema found; refusing an empty backup")
        result = subprocess.run(
            [
                str(bin_dir / "pg_dump"),
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--schema",
                schema,
                "--snapshot",
                snapshot_id,
            ],
            env=tool_env(direct_url()),
            capture_output=True,
            timeout=120,
        )
        if result.returncode:
            raise RuntimeError("pg_dump failed; credentials and database contents were not logged")
    report = {
        "created_at": datetime.now(UTC).isoformat(),
        "schema": schema,
        "tables": expected,
        "dump_sha256": hashlib.sha256(result.stdout).hexdigest(),
    }
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        for name, content in (
            ("database.dump", result.stdout),
            ("manifest.json", json.dumps(report).encode()),
        ):
            info = tarfile.TarInfo(name)
            info.mode = 0o600
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return archive.getvalue(), report


def verify(archive: Path, key: Path, bin_dir: Path) -> dict[str, Any]:
    plaintext = decrypt_archive(archive, key)
    with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tar:
        dump = tar.extractfile("database.dump").read()
        report = json.load(tar.extractfile("manifest.json"))
    if hashlib.sha256(dump).hexdigest() != report["dump_sha256"]:
        raise RuntimeError("Dump checksum mismatch")
    database = "coach_restore_" + uuid4().hex
    source_url = direct_url()
    parsed = urlsplit(source_url)
    restore_url = urlunsplit(parsed._replace(path="/" + database))
    with closing(psycopg.connect(source_url, autocommit=True)) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            result = subprocess.run(
                [
                    str(bin_dir / "pg_restore"),
                    "--exit-on-error",
                    "--no-owner",
                    "--no-acl",
                    "--dbname",
                    database,
                ],
                env=tool_env(source_url, database),
                input=dump,
                capture_output=True,
                timeout=120,
            )
            if result.returncode:
                raise RuntimeError("pg_restore failed in the disposable verification database")
            with closing(psycopg.connect(restore_url)) as db:
                if manifest(db, report["schema"]) != report["tables"]:
                    raise RuntimeError("Restored table contents differ from the snapshot")
                rows = db.execute(
                    sql.SQL("SELECT ciphertext FROM {}.private_assets").format(
                        sql.Identifier(report["schema"])
                    )
                ).fetchall()
                for (encrypted,) in rows:
                    postgres.cipher().decrypt(bytes(encrypted))
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))
    report["restore_verified"] = True
    report["private_assets_decrypted"] = len(rows)
    report["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=Path(".env.local"))
    parser.add_argument("--key", type=Path, required=True)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--output", type=Path)
    output.add_argument("--output-directory", type=Path)
    parser.add_argument("--require-branch")
    parser.add_argument("--bin-dir", type=Path, default=Path("/opt/homebrew/opt/libpq/bin"))
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    load_dotenv(args.env, override=True)
    if args.require_branch and os.environ.get("NEON_BRANCH") != args.require_branch:
        raise RuntimeError("Backup environment points at the wrong Neon branch")
    if args.output is None:
        args.output = args.output_directory / (
            "neon-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".enc"
        )
    if not args.verify_only:
        if args.output.exists():
            raise RuntimeError("Backup path already exists; use a new filename")
        plaintext, _ = snapshot(args.bin_dir)
        private = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
        public = private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        with args.output.open("xb") as handle:
            handle.write(encrypt_archive(plaintext, public))
    report = verify(args.output, args.key, args.bin_dir)
    args.output.with_suffix(".verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "archive": str(args.output),
                "restore_verified": report["restore_verified"],
                "tables_compared": len(report["tables"]),
                "private_assets_decrypted": report["private_assets_decrypted"],
            }
        )
    )


if __name__ == "__main__":
    main()
