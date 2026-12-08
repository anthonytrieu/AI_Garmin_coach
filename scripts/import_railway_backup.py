"""Restore a verified encrypted Railway snapshot into an empty Postgres schema.

Use a rehearsal branch first. Existing data is never overwritten. Private assets
are encrypted with the backend's separate GARMIN_ENCRYPTION_KEY before insertion.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from psycopg import sql
from railway_backup import decrypt_archive, verify

from garmin_coach.web import postgres

TABLES = {
    "tracking.db": ("records", "mutations", "meta"),
    "chat.db": ("conversations", "messages"),
    "auth.db": ("device_sessions", "setup_links"),
}


def table_digest(rows: list[Any]) -> str:
    values = sorted(json.dumps(tuple(row), ensure_ascii=True) for row in rows)
    return hashlib.sha256("\n".join(values).encode()).hexdigest()


def import_snapshot(archive: Path, key: Path) -> dict[str, Any]:
    report = verify(archive, key)
    postgres.initialize()
    archive_bytes = decrypt_archive(archive, key)
    with tempfile.TemporaryDirectory(prefix="garmin-neon-import-") as temporary:
        root = Path(temporary)
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tar:
            tar.extractall(root, filter="data")
        with closing(postgres.Connection(direct=True)) as db, db:
            for namespace in ("auth", "chat", "tracking", "assets"):
                db.namespace = namespace
                postgres.begin_write(db)
            for table in (
                "records",
                "mutations",
                "conversations",
                "messages",
                "device_sessions",
                "setup_links",
                "private_assets",
            ):
                count = db.raw.execute(
                    sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))
                ).fetchone()
                if count and count[0]:
                    raise RuntimeError("Destination contains data; refusing to overwrite it")
            for name, tables in TABLES.items():
                with closing(sqlite3.connect(root / "data/coach" / name)) as source:
                    for table in tables:
                        columns = [
                            row[1] for row in source.execute(f'PRAGMA table_info("{table}")')
                        ]
                        if table == "conversations":
                            rows = source.execute("SELECT *,rowid FROM conversations").fetchall()
                            columns.append("sort_id")
                        else:
                            rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
                        if table == "meta":
                            db.execute("DELETE FROM meta")
                        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                            sql.Identifier(table),
                            sql.SQL(",").join(map(sql.Identifier, columns)),
                            sql.SQL(",").join(sql.Placeholder() for _ in columns),
                        )
                        with db.raw.cursor() as cursor:
                            cursor.executemany(statement, rows)
                        check_columns = columns[:-1] if table == "conversations" else columns
                        restored = db.raw.execute(
                            sql.SQL("SELECT {} FROM {}").format(
                                sql.SQL(",").join(map(sql.Identifier, check_columns)),
                                sql.Identifier(table),
                            )
                        ).fetchall()
                        expected = report["databases"][f"data/coach/{name}"]["tables"][table]
                        digest = table_digest([tuple(row.values()) for row in restored])
                        if len(restored) != expected["rows"] or digest != expected["sha256"]:
                            raise RuntimeError(
                                f"Content comparison failed for {table}; rolled back"
                            )
                    if name == "chat.db":
                        sequence = source.execute(
                            "SELECT seq FROM sqlite_sequence WHERE name='messages'"
                        ).fetchone()
                        # Retain deleted-message sequence values to avoid reusing IDs.
                        db.execute(
                            "SELECT setval(pg_get_serial_sequence('messages','id'),?,?)",
                            (
                                max(int(sequence[0]) if sequence else 0, 1),
                                bool(sequence and sequence[0] > 0),
                            ),
                        )
                        db.execute(
                            "SELECT setval(pg_get_serial_sequence('conversations','sort_id'),"
                            "GREATEST(COALESCE(MAX(sort_id),0),1),COUNT(*)>0) FROM conversations"
                        )
            asset_count = 0
            for directory in ("garmin", "private"):
                for path in sorted((root / "data" / directory).rglob("*")):
                    if path.is_file():
                        relative = path.relative_to(root / "data").as_posix()
                        encrypted = postgres.cipher().encrypt(path.read_bytes())
                        db.execute(
                            "INSERT INTO private_assets VALUES (?,?,1)", (relative, encrypted)
                        )
                        restored = db.execute(
                            "SELECT ciphertext FROM private_assets WHERE path=?", (relative,)
                        ).fetchone()
                        if (
                            restored is None
                            or postgres.cipher().decrypt(bytes(restored[0])) != path.read_bytes()
                        ):
                            raise RuntimeError("Private asset comparison failed; rolled back")
                        asset_count += 1
            # Runtime secrets are transferred separately to backend env, never to the frontend.
            report["postgres"] = {
                "schema": postgres.schema_name(),
                "tables_compared": 7,
                "private_assets_compared": asset_count,
                "all_values_match": True,
            }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=Path(".env.local"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    load_dotenv(args.env, override=True)
    result = import_snapshot(args.archive, args.key)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["postgres"]))


if __name__ == "__main__":
    main()
