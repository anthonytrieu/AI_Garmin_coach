"""Export current Postgres data into a verified SQLite-compatible recovery archive.

Pause new logs/messages before invoking this during rollback. This only produces
an archive; it never writes to Railway or switches Vercel. Restore while Railway
is stopped, validate it, then switch forwarding. Never switch back to stale data.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from dotenv import load_dotenv
from psycopg import sql
from railway_backup import database_manifest, encrypt_archive, verify

import garmin_coach
from garmin_coach.web import access, postgres, store

TRACKING_SCHEMA = """
CREATE TABLE records (kind TEXT NOT NULL,id TEXT NOT NULL,revision INTEGER NOT NULL,
    data TEXT,updated TEXT NOT NULL,PRIMARY KEY(kind,id));
CREATE TABLE mutations (id TEXT PRIMARY KEY,request TEXT,result TEXT);
CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK(id=1),position INTEGER);
PRAGMA user_version=1;
"""


def export_snapshot(output: Path, key: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="garmin-rollback-") as temporary:
        root = Path(temporary)
        data = root / "data/coach"
        data.mkdir(parents=True)
        schemas = {
            "tracking.db": TRACKING_SCHEMA,
            "chat.db": store._SCHEMA,
            "auth.db": access._SCHEMA,
        }
        tables = {
            "tracking.db": ("records", "mutations", "meta"),
            "chat.db": ("conversations", "messages"),
            "auth.db": ("device_sessions", "setup_links"),
        }
        with closing(postgres.Connection(direct=True)) as source:
            # Connection's SET LOCAL has started a transaction but read no data.
            source.raw.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            for filename, schema in schemas.items():
                with closing(sqlite3.connect(data / filename)) as dest, dest:
                    dest.executescript(schema)
                    for table in tables[filename]:
                        columns = [row[1] for row in dest.execute(f'PRAGMA table_info("{table}")')]
                        if table == "conversations":
                            columns.insert(0, "sort_id")
                        rows = source.raw.execute(
                            sql.SQL("SELECT {} FROM {}").format(
                                sql.SQL(",").join(map(sql.Identifier, columns)),
                                sql.Identifier(table),
                            )
                        ).fetchall()
                        if table == "conversations":
                            columns[0] = "rowid"
                        names = ",".join('"' + column + '"' for column in columns)
                        placeholders = ",".join("?" for _ in columns)
                        dest.executemany(
                            f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})',
                            [tuple(row.values()) for row in rows],
                        )
                        restored = dest.execute(f'SELECT {names} FROM "{table}"').fetchall()
                        original = [tuple(row.values()) for row in rows]
                        if sorted(map(json.dumps, restored)) != sorted(map(json.dumps, original)):
                            raise RuntimeError("Rollback export contents differ from Postgres")
                    if filename == "chat.db":
                        sequence = source.execute(
                            "SELECT last_value FROM pg_sequences WHERE schemaname=? "
                            "AND sequencename='messages_id_seq'",
                            (postgres.schema_name(),),
                        ).fetchone()
                        if sequence and sequence[0]:
                            dest.execute("DELETE FROM sqlite_sequence WHERE name='messages'")
                            dest.execute(
                                "INSERT INTO sqlite_sequence VALUES ('messages',?)", (sequence[0],)
                            )
                (data / filename).chmod(0o600)
            for row in source.execute("SELECT path,ciphertext FROM private_assets").fetchall():
                path = root / "data" / row[0]
                if not path.resolve().is_relative_to((root / "data").resolve()):
                    raise RuntimeError("Invalid private asset path")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(postgres.cipher().decrypt(bytes(row[1])))
                path.chmod(0o600)
        shutil.copytree(
            Path(garmin_coach.__file__).parent,
            root / "application/garmin_coach",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        config = {
            k: v
            for k, v in os.environ.items()
            if k.startswith(("GROQ_", "WEATHER_")) or k in ("COACH_ORIGIN", "GARMIN_COACH_ENV")
        }
        (root / "runtime-config.json").write_text(json.dumps(config))
        manifest = {
            "version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "deployment": "postgres-rollback-export",
            "databases": {f"data/coach/{name}": database_manifest(data / name) for name in schemas},
            "files": {
                p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*")
                if p.is_file()
            },
        }
        (root / "manifest.json").write_text(json.dumps(manifest))
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    tar.add(path, arcname=path.relative_to(root), recursive=False)
        private = serialization.load_pem_private_key(key.read_bytes(), password=None)
        public = private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        with output.open("xb") as handle:
            handle.write(encrypt_archive(archive.getvalue(), public))
    report = verify(output, key)
    output.with_suffix(".verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=Path(".env.local"))
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    load_dotenv(args.env, override=True)
    report = export_snapshot(args.output, args.key)
    print(
        json.dumps(
            {
                "archive": str(args.output),
                "restored_databases": len(report["databases"]),
                "files_verified": report["files_verified"],
            }
        )
    )


if __name__ == "__main__":
    main()
