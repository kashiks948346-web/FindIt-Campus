
import sqlite3
import tomllib
from pathlib import Path
import psycopg

ROOT = Path(__file__).resolve().parent

source = sqlite3.connect(
    f"file:{(ROOT / 'database' / 'findit_campus.db').as_posix()}?mode=ro",
    uri=True
)
source.row_factory = sqlite3.Row

with open(ROOT / ".streamlit" / "secrets.toml", "rb") as f:
    url = tomllib.load(f)["DATABASE_URL"]

tables = [
    "posts", "admin_logs", "comments", "direct_messages",
    "follow_requests", "follows", "item_reports", "likes",
    "message_requests", "notifications", "stories",
    "claims", "match_results"
]

print("\nTIMESTAMP DIFFERENCE INSPECTION")
print("=" * 65)

try:
    with psycopg.connect(url, connect_timeout=15, sslmode="require") as dst:
        with dst.cursor() as cur:
            for table in tables:
                info = source.execute(
                    f'PRAGMA table_info("{table}")'
                ).fetchall()

                columns = [
                    r["name"] for r in info
                    if r["name"] in (
                        "created_at", "expires_at", "report_date"
                    )
                ]

                pk = [r["name"] for r in info if r["pk"] > 0]

                if not columns or not pk:
                    continue

                print(f"\nTABLE: {table}")

                for col in columns:
                    print(f"\n  COLUMN: {col}")

                    for row in source.execute(
                        f'SELECT * FROM "{table}" ORDER BY "{pk[0]}"'
                    ):
                        record_id = row[pk[0]]
                        sqlite_value = row[col]

                        cur.execute(
                            f'SELECT "{col}" FROM public."{table}" '
                            f'WHERE "{pk[0]}" = %s',
                            (record_id,)
                        )
                        result = cur.fetchone()

                        if result is None:
                            print(f"  ID {record_id}: missing in Supabase")
                            continue

                        pg_value = result[0]

                        if str(sqlite_value) != str(pg_value):
                            print(f"  ID: {record_id}")
                            print(f"    SQLite:   {sqlite_value!r}")
                            print(f"    Supabase: {pg_value!r}")

finally:
    source.close()

print("\nInspection complete. No records were modified.")
