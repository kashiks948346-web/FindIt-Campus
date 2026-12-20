"""FindIt Campus SQLite -> PostgreSQL migration. Dry-run by default.

The source database is opened read-only. The destination is never truncated or
otherwise cleared. Apply only after reviewing the dry-run and confirming the
Supabase target is the intended empty project.
"""
from __future__ import annotations
import argparse
import sqlite3
import tomllib
from pathlib import Path
import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "database" / "findit_campus.db"
SECRETS = ROOT / ".streamlit" / "secrets.toml"


def table_order(src, tables):
    deps = {t: set() for t in tables}
    for table in tables:
        for fk in src.execute(f'PRAGMA foreign_key_list("{table}")'):
            parent = fk[2]
            if parent in deps and parent != table:
                deps[table].add(parent)
    # SQLite's posts table may lack an enforced FK to users even though the
    # PostgreSQL schema and application semantics require users first.
    # Prefer users among currently-ready tables, then retain deterministic order.
    ordered, pending = [], set(tables)
    while pending:
        ready = [t for t in pending if not (deps[t] & pending)]
        ready.sort(key=lambda t: (t != "users", t))
        if not ready:
            cycle = ", ".join(sorted(pending))
            raise RuntimeError(f"Foreign-key cycle detected; refusing automatic migration: {cycle}")
        ordered.extend(ready)
        pending.difference_update(ready)
    return ordered, deps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='copy rows; default is read-only dry run')
    args = ap.parse_args()
    if not SOURCE.is_file() or not SECRETS.is_file():
        raise SystemExit(f"Required file missing: {SOURCE if not SOURCE.is_file() else SECRETS}")
    with SECRETS.open('rb') as f:
        url = tomllib.load(f)['DATABASE_URL']

    src = sqlite3.connect(f"file:{SOURCE.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    ordered, deps = table_order(src, tables)
    print(f"SQLite source: {SOURCE}")
    print(f"Tables: {len(tables)}")
    print("Dependency order:", " -> ".join(ordered))
    if "users" in ordered and "posts" in ordered and ordered.index("users") > ordered.index("posts"):
        raise RuntimeError("Unsafe order: users must be migrated before posts.")

    try:
        with psycopg.connect(url, connect_timeout=15) as dst:
            with dst.cursor() as cur:
                cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
                target = {r[0] for r in cur.fetchall()}
                missing_tables = set(tables) - target
                if missing_tables:
                    raise RuntimeError("Missing destination tables: " + ", ".join(sorted(missing_tables)))
                plans = []
                for t in ordered:
                    source_cols = [r[1] for r in src.execute(f'PRAGMA table_info("{t}")')]
                    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s", (t,))
                    dest_cols = {r[0] for r in cur.fetchall()}
                    missing_cols = set(source_cols) - dest_cols
                    if missing_cols:
                        raise RuntimeError(f"Destination table {t} missing source columns: {', '.join(sorted(missing_cols))}")
                    count = src.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                    cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(t)))
                    dest_count = cur.fetchone()[0]
                    plans.append((t, source_cols, count, dest_count))
                print("\nPreflight:")
                for t, cols, count, dest_count in plans:
                    print(f"  {t}: source={count}, destination_before={dest_count}, columns={len(cols)}")
                if not args.apply:
                    print("\nDRY RUN ONLY — no rows changed.")
                    print("Review the destination_before values. If any are non-zero, do not apply without reviewing duplicates.")
                    return
                # Avoid ambiguous merge/overwrite semantics. Require an empty target.
                occupied = [(t, n) for t, _, _, n in plans if n]
                if occupied:
                    raise RuntimeError("Refusing to apply because destination tables are not empty: " + ", ".join(f"{t}={n}" for t,n in occupied))

                inserted = {}
                with dst.transaction():
                    for t, cols, expected, _ in plans:
                        col_sql = sql.SQL(', ').join(map(sql.Identifier, cols))
                        stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING 1").format(
                            sql.Identifier(t), col_sql,
                            sql.SQL(', ').join(sql.Placeholder() for _ in cols))
                        actual = 0
                        # Stream source rows to avoid loading the whole database into RAM.
                        cursor = src.execute(sqlite_select(t, cols))
                        for row in cursor:
                            cur.execute(stmt, tuple(row[c] for c in cols))
                            cur.fetchone()
                            actual += 1
                        inserted[t] = actual
                        if actual != expected:
                            raise RuntimeError(f"Count mismatch for {t}: expected {expected}, inserted {actual}")
                    # Reset identity sequences after preserving explicit IDs.
                    for t, cols, _, _ in plans:
                        if 'id' in cols:
                            cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", (f'public.{t}',))
                            seq = cur.fetchone()[0]
                            if seq:
                                cur.execute(sql.SQL("SELECT setval(%s, COALESCE((SELECT MAX(id) FROM {}), 1), EXISTS(SELECT 1 FROM {}))").format(sql.Identifier(t), sql.Identifier(t)), (seq,))
                print("\nMigration committed. Actual inserted rows:")
                for t, n in inserted.items():
                    print(f"  {t}: {n}")
                print("Validate all destination counts before switching the app.")
    finally:
        src.close()


def sqlite_select(table, cols):
    # Identifiers originate from SQLite schema metadata; quote embedded quotes.
    qtable = '"' + table.replace('"', '""') + '"'
    qcols = ', '.join('"' + c.replace('"', '""') + '"' for c in cols)
    return f"SELECT {qcols} FROM {qtable}"


if __name__ == '__main__':
    main()
