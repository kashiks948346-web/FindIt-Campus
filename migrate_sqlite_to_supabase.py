"""One-time, non-destructive FindIt Campus SQLite -> Supabase PostgreSQL migration.

Run from the FindIt-Campus-Cloud project folder:
  pip install -r requirements.txt
  pip install 'sqlalchemy>=2.0,<3' 'psycopg[binary]>=3.1,<4'
  set SUPABASE_DB_URL=postgresql+psycopg://...   # PowerShell: $env:SUPABASE_DB_URL="..."
  python migrate_sqlite_to_supabase.py --sqlite database/findit_campus.db

This script refuses to overwrite any non-empty destination table. It does not
modify the SQLite source. Back up the Supabase project before running.
"""
from __future__ import annotations
import argparse, os, sys
from pathlib import Path
from sqlalchemy import MetaData, Table, create_engine, text
from sqlalchemy.engine import make_url

EXCLUDED = {"sqlite_sequence"}
BATCH_SIZE = 500

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", default="database/findit_campus.db")
    args = ap.parse_args()
    source = Path(args.sqlite).resolve()
    if not source.is_file():
        raise SystemExit(f"SQLite file not found: {source}")
    raw_url = os.environ.get("SUPABASE_DB_URL", "").strip()
    if not raw_url:
        raise SystemExit("SUPABASE_DB_URL is not set. Do not put credentials in this script.")
    url = make_url(raw_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    elif url.drivername == "postgresql+psycopg2":
        url = url.set(drivername="postgresql+psycopg")
    if not url.drivername.startswith("postgresql"):
        raise SystemExit("SUPABASE_DB_URL must be a PostgreSQL connection URI.")

    src_engine = create_engine(f"sqlite+pysqlite:///{source.as_posix()}?mode=ro&uri=true")
    dst_engine = create_engine(url, pool_pre_ping=True, connect_args={"sslmode": "require"})
    src_meta = MetaData()
    src_meta.reflect(bind=src_engine)
    tables = [src_meta.tables[n] for n in sorted(src_meta.tables) if n not in EXCLUDED]
    if not tables:
        raise SystemExit("No application tables found in SQLite database.")

    with src_engine.connect() as src, dst_engine.begin() as dst:
        # Safety gate: no overwriting existing data.
        existing = dst.execute(text("""SELECT table_name FROM information_schema.tables
            WHERE table_schema='public' AND table_type='BASE TABLE'""")).scalars().all()
        app_names = {t.name for t in tables}
        for name in app_names.intersection(existing):
            count = dst.execute(text(f'SELECT COUNT(*) FROM "{name}"')).scalar_one()
            if count:
                raise SystemExit(f"Destination table {name!r} already contains {count} rows. Aborting without changes.")

        # Build PostgreSQL schema from reflected SQLite definitions.
        pg_meta = MetaData()
        for table in tables:
            table.to_metadata(pg_meta)
        pg_meta.create_all(dst_engine, checkfirst=True)

        source_counts = {}
        for table in tables:
            rows = src.execute(table.select()).mappings().all()
            source_counts[table.name] = len(rows)
            if rows:
                pg_table = pg_meta.tables[table.name]
                for start in range(0, len(rows), BATCH_SIZE):
                    dst.execute(pg_table.insert(), [dict(r) for r in rows[start:start+BATCH_SIZE]])

        # Set generated integer primary-key sequences above preserved IDs.
        for table in tables:
            pk_cols = list(table.primary_key.columns)
            if len(pk_cols) == 1 and str(pk_cols[0].type).upper().startswith("INTEGER"):
                col = pk_cols[0].name
                dst.execute(text("""SELECT setval(
                    pg_get_serial_sequence(:tbl, :col),
                    COALESCE((SELECT MAX(""" + '"' + col + '"' + """ ) FROM """ + '"' + table.name + '"' + """), 1),
                    EXISTS(SELECT 1 FROM """ + '"' + table.name + '"' + """))"""),
                    {"tbl": table.name, "col": col})

        # Verify exact row counts before commit.
        mismatches = []
        for table in tables:
            actual = dst.execute(text(f'SELECT COUNT(*) FROM "{table.name}"')).scalar_one()
            if actual != source_counts[table.name]:
                mismatches.append((table.name, source_counts[table.name], actual))
        if mismatches:
            raise RuntimeError(f"Count verification failed; transaction will roll back: {mismatches}")

    print("Migration completed and row counts verified:")
    for name, count in sorted(source_counts.items()):
        print(f"  {name}: {count}")
    print(f"TOTAL: {sum(source_counts.values())}")
    print("Note: media files are NOT migrated by this database script.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"MIGRATION FAILED: {exc}", file=sys.stderr)
        raise
