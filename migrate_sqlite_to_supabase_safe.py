"""Safe, non-destructive FindIt Campus SQLite -> Supabase migration.

Default mode is DRY RUN. Use --apply only after reviewing the dry-run output.
Source SQLite database is read-only; destination rows are never deleted or truncated.
"""
from __future__ import annotations
import argparse
import tomllib
import sqlite3
from pathlib import Path
import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent
SQLITE_PATH = ROOT / "database" / "findit_campus.db"
SECRETS_PATH = ROOT / ".streamlit" / "secrets.toml"


def read_order(src: sqlite3.Connection, tables: list[str]) -> list[str]:
    deps = {t: set() for t in tables}
    for t in tables:
        for row in src.execute(f'PRAGMA foreign_key_list("{t}")'):
            parent = row[2]
            if parent in deps and parent != t:
                deps[t].add(parent)
    result, pending = [], set(tables)
    while pending:
        ready = sorted(t for t in pending if not (deps[t] & pending))
        if not ready:
            # Cyclic foreign keys: insert remaining tables after parents where possible.
            result.extend(sorted(pending)); break
        result.extend(ready)
        pending.difference_update(ready)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Actually copy rows; default is dry-run")
    args = parser.parse_args()
    if not SQLITE_PATH.exists():
        raise SystemExit(f"SQLite database not found: {SQLITE_PATH}")
    if not SECRETS_PATH.exists():
        raise SystemExit(f"Secrets file not found: {SECRETS_PATH}")
    with SECRETS_PATH.open("rb") as f:
        database_url = tomllib.load(f)["DATABASE_URL"]

    src = sqlite3.connect(f"file:{SQLITE_PATH.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    order = read_order(src, tables)
    print(f"Source: {SQLITE_PATH}")
    print(f"Tables found: {len(tables)}")
    print("Migration order:", ", ".join(order))

    with psycopg.connect(database_url, connect_timeout=15) as dst:
        with dst.cursor() as cur:
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
            target_tables = {r[0] for r in cur.fetchall()}
            missing = set(tables) - target_tables
            if missing:
                raise SystemExit("Destination is missing tables: " + ", ".join(sorted(missing)))
            plans = []
            for table in order:
                src_cols = [r[1] for r in src.execute(f'PRAGMA table_info("{table}")')]
                cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position", (table,))
                dst_cols = {r[0] for r in cur.fetchall()}
                cols = [c for c in src_cols if c in dst_cols]
                count = src.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                plans.append((table, cols, count))
            print("\nDry-run plan:")
            for table, cols, count in plans:
                print(f"  {table}: {count} rows; {len(cols)} matching columns")
                if not cols:
                    raise SystemExit(f"No matching columns for {table}")
            if not args.apply:
                print("\nDRY RUN ONLY. No destination rows were changed.")
                print("After reviewing this output, run with --apply to copy records.")
                return

            print("\nCopying rows (destination transaction; no deletes/truncates)...")
            copied = {}
            for table, cols, _ in plans:
                quoted_cols = sql.SQL(", ").join(map(sql.Identifier, cols))
                insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                    sql.Identifier(table), quoted_cols,
                    sql.SQL(", ").join(sql.Placeholder() for _ in cols),
                )
                rows = src.execute(f'SELECT {", ".join(chr(34)+c+chr(34) for c in cols)} FROM "{table}"').fetchall()
                before = cur.rowcount
                for row in rows:
                    cur.execute(insert, tuple(row[c] for c in cols))
                copied[table] = len(rows)
            # Align serial/identity sequences with the maximum preserved id.
            for table, cols, _ in plans:
                if "id" in cols:
                    cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", (table,))
                    seq = cur.fetchone()[0]
                    if seq:
                        cur.execute(sql.SQL("SELECT setval(%s, COALESCE((SELECT MAX(id) FROM {}), 1), EXISTS(SELECT 1 FROM {}))").format(sql.Identifier(table), sql.Identifier(table)), (seq,))
            dst.commit()
            print("\nMigration committed. Rows considered per table:")
            for table, count in copied.items():
                print(f"  {table}: {count}")
            print("Validate destination counts against the source before switching app.py.")
    src.close()

if __name__ == "__main__":
    main()
