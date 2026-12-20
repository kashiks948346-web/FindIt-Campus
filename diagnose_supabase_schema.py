"""Read-only schema comparison for FindIt Campus SQLite and Supabase."""
from pathlib import Path
import sqlite3, tomllib
import psycopg

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'database' / 'findit_campus.db'
SECRETS = ROOT / '.streamlit' / 'secrets.toml'

if not SOURCE.is_file():
    raise SystemExit(f'SQLite database not found: {SOURCE}')
with SECRETS.open('rb') as f:
    url = tomllib.load(f)['DATABASE_URL']

src = sqlite3.connect(f'file:{SOURCE.as_posix()}?mode=ro', uri=True)
src.row_factory = sqlite3.Row
try:
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    with psycopg.connect(url, connect_timeout=15) as dst:
        with dst.cursor() as cur:
            print(f'Source tables: {len(tables)}')
            issues = 0
            for table in tables:
                source_info = list(src.execute(f'PRAGMA table_info("{table}")'))
                source_cols = {r['name']: r for r in source_info}
                cur.execute("""SELECT column_name, data_type, is_nullable, column_default
                               FROM information_schema.columns
                               WHERE table_schema='public' AND table_name=%s""", (table,))
                dest_cols = {r[0]: r for r in cur.fetchall()}
                missing = sorted(set(source_cols) - set(dest_cols))
                if missing:
                    issues += len(missing)
                    print(f'\n{table}: missing destination columns:')
                    for col in missing:
                        r = source_cols[col]
                        print(f"  {col}: SQLite type={r['type']!r}, notnull={r['notnull']}, default={r['dflt_value']!r}, pk={r['pk']}")
                else:
                    print(f'{table}: columns OK ({len(source_cols)})')
            print(f'\nTotal missing columns: {issues}')
            print('READ ONLY: no schema or records were changed.')
finally:
    src.close()
"""Read-only schema comparison for FindIt Campus SQLite and Supabase."""
from pathlib import Path
import sqlite3, tomllib
import psycopg

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'database' / 'findit_campus.db'
SECRETS = ROOT / '.streamlit' / 'secrets.toml'

if not SOURCE.is_file():
    raise SystemExit(f'SQLite database not found: {SOURCE}')
with SECRETS.open('rb') as f:
    url = tomllib.load(f)['DATABASE_URL']

src = sqlite3.connect(f'file:{SOURCE.as_posix()}?mode=ro', uri=True)
src.row_factory = sqlite3.Row
try:
    tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    with psycopg.connect(url, connect_timeout=15) as dst:
        with dst.cursor() as cur:
            print(f'Source tables: {len(tables)}')
            issues = 0
            for table in tables:
                source_info = list(src.execute(f'PRAGMA table_info("{table}")'))
                source_cols = {r['name']: r for r in source_info}
                cur.execute("""SELECT column_name, data_type, is_nullable, column_default
                               FROM information_schema.columns
                               WHERE table_schema='public' AND table_name=%s""", (table,))
                dest_cols = {r[0]: r for r in cur.fetchall()}
                missing = sorted(set(source_cols) - set(dest_cols))
                if missing:
                    issues += len(missing)
                    print(f'\n{table}: missing destination columns:')
                    for col in missing:
                        r = source_cols[col]
                        print(f"  {col}: SQLite type={r['type']!r}, notnull={r['notnull']}, default={r['dflt_value']!r}, pk={r['pk']}")
                else:
                    print(f'{table}: columns OK ({len(source_cols)})')
            print(f'\nTotal missing columns: {issues}')
            print('READ ONLY: no schema or records were changed.')
finally:
    src.close()
