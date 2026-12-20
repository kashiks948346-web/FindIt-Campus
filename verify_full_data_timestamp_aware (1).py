"""
Read-only full-content comparison of FindIt Campus SQLite and Supabase.

Compares every column and row in the 17 application tables.
No INSERT, UPDATE, DELETE, DDL, or sequence changes are performed.
"""
from __future__ import annotations

import sqlite3
import tomllib
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent
SQLITE_PATH = ROOT / "database" / "findit_campus.db"
SECRETS_PATH = ROOT / ".streamlit" / "secrets.toml"

TABLES = [
    "users", "posts", "admin_logs", "comments",
    "direct_messages", "follow_requests", "follows",
    "item_reports", "likes", "message_requests",
    "notifications", "post_reshares", "saved_posts",
    "stories", "user_blocks", "claims", "match_results",
]


def normalize(value):
    """
    Normalize equivalent SQLite/PostgreSQL values.

    In particular, SQLite timestamp TEXT such as
    '2026-12-19 10:30:00' is compared as a datetime with a PostgreSQL
    datetime object carrying the same value. Timezone-aware values are
    converted to UTC; naive values remain naive (no timezone is guessed).
    """
    if value is None:
        return ("null",)

    if isinstance(value, bool):
        return ("number", Decimal(int(value)))

    if isinstance(value, int):
        return ("number", Decimal(value))

    if isinstance(value, Decimal):
        return ("number", value.normalize())

    if isinstance(value, float):
        return ("number", Decimal(str(value)).normalize())

    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
            return ("datetime-aware-utc", value.isoformat(timespec="microseconds"))
        return ("datetime-naive", value.isoformat(sep=" ", timespec="microseconds"))

    if isinstance(value, date):
        return ("date", value.isoformat())

    if isinstance(value, memoryview):
        return ("bytes", bytes(value))

    if isinstance(value, (bytes, bytearray)):
        return ("bytes", bytes(value))

    if isinstance(value, str):
        candidate = value.strip()

        # Parse ISO-like date/time strings stored by SQLite as TEXT.
        # Do not parse arbitrary text or numeric-looking strings.
        if candidate:
            iso_candidate = candidate[:-1] + "+00:00" if candidate.endswith(("Z", "z")) else candidate
            try:
                parsed_dt = datetime.fromisoformat(iso_candidate)
            except ValueError:
                parsed_dt = None

            if parsed_dt is not None:
                if parsed_dt.tzinfo is not None:
                    parsed_dt = parsed_dt.astimezone(timezone.utc)
                    return ("datetime-aware-utc", parsed_dt.isoformat(timespec="microseconds"))
                return ("datetime-naive", parsed_dt.isoformat(sep=" ", timespec="microseconds"))

            try:
                parsed_date = date.fromisoformat(candidate)
            except ValueError:
                parsed_date = None

            if parsed_date is not None:
                return ("date", parsed_date.isoformat())

        return ("text", value)

    return (type(value).__name__, value)


def quote_sqlite_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def main():
    if not SQLITE_PATH.is_file():
        raise SystemExit(f"SQLite database not found: {SQLITE_PATH}")
    if not SECRETS_PATH.is_file():
        raise SystemExit(f"Secrets file not found: {SECRETS_PATH}")

    with SECRETS_PATH.open("rb") as f:
        database_url = tomllib.load(f)["DATABASE_URL"]

    source = sqlite3.connect(
        f"file:{SQLITE_PATH.as_posix()}?mode=ro",
        uri=True,
    )
    source.row_factory = sqlite3.Row

    all_match = True
    total_source_rows = 0
    total_destination_rows = 0
    total_mismatched_rows = 0
    total_mismatched_fields = 0

    print("\nFULL DATA-INTEGRITY COMPARISON (TIMESTAMP-AWARE)")
    print("=" * 76)
    print("READ ONLY: neither database will be modified.")
    print("Naive timestamps are compared as naive; timezone-aware values are normalized to UTC.")

    try:
        with psycopg.connect(
            database_url,
            connect_timeout=20,
            sslmode="require",
        ) as destination:
            with destination.cursor() as cursor:
                for table in TABLES:
                    source_info = list(
                        source.execute(
                            f"PRAGMA table_info({quote_sqlite_identifier(table)})"
                        )
                    )

                    if not source_info:
                        print(f"\n{table}: FAIL — source table missing")
                        all_match = False
                        continue

                    source_columns = [row["name"] for row in source_info]
                    pk_columns = [
                        row["name"]
                        for row in sorted(source_info, key=lambda r: r["pk"])
                        if row["pk"] > 0
                    ]

                    cursor.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = %s
                        """,
                        (table,),
                    )
                    destination_columns = {row[0] for row in cursor.fetchall()}
                    missing_columns = [
                        col for col in source_columns
                        if col not in destination_columns
                    ]

                    if missing_columns:
                        print(
                            f"\n{table}: FAIL — missing destination columns: "
                            + ", ".join(missing_columns)
                        )
                        all_match = False
                        continue

                    if not pk_columns:
                        print(f"\n{table}: FAIL — primary key not found")
                        all_match = False
                        continue

                    source_select_cols = ", ".join(
                        quote_sqlite_identifier(col) for col in source_columns
                    )
                    source_order = ", ".join(
                        quote_sqlite_identifier(col) for col in pk_columns
                    )
                    source_rows = source.execute(
                        f"SELECT {source_select_cols} "
                        f"FROM {quote_sqlite_identifier(table)} "
                        f"ORDER BY {source_order}"
                    ).fetchall()

                    destination_select_cols = sql.SQL(", ").join(
                        sql.Identifier(col) for col in source_columns
                    )
                    destination_order = sql.SQL(", ").join(
                        sql.Identifier(col) for col in pk_columns
                    )
                    cursor.execute(
                        sql.SQL("SELECT {} FROM public.{} ORDER BY {}").format(
                            destination_select_cols,
                            sql.Identifier(table),
                            destination_order,
                        )
                    )
                    destination_rows = cursor.fetchall()

                    source_by_key = {}
                    for row in source_rows:
                        key = tuple(normalize(row[col]) for col in pk_columns)
                        source_by_key[key] = row

                    destination_by_key = {}
                    for row in destination_rows:
                        key = tuple(
                            normalize(row[source_columns.index(col)])
                            for col in pk_columns
                        )
                        destination_by_key[key] = row

                    source_keys = set(source_by_key)
                    destination_keys = set(destination_by_key)
                    missing_keys = source_keys - destination_keys
                    extra_keys = destination_keys - source_keys

                    mismatched_rows = 0
                    mismatched_fields = 0
                    mismatch_columns = set()
                    examples = []

                    for key in sorted(source_keys & destination_keys, key=repr):
                        src_row = source_by_key[key]
                        dst_row = destination_by_key[key]
                        row_different = False

                        for index, col in enumerate(source_columns):
                            src_value = normalize(src_row[col])
                            dst_value = normalize(dst_row[index])

                            if src_value != dst_value:
                                mismatched_fields += 1
                                mismatch_columns.add(col)
                                row_different = True
                                if len(examples) < 5:
                                    examples.append(
                                        (key, col, src_row[col], dst_row[index])
                                    )

                        if row_different:
                            mismatched_rows += 1

                    row_count_match = len(source_rows) == len(destination_rows)
                    table_match = (
                        row_count_match
                        and not missing_keys
                        and not extra_keys
                        and mismatched_rows == 0
                    )

                    total_source_rows += len(source_rows)
                    total_destination_rows += len(destination_rows)
                    total_mismatched_rows += mismatched_rows
                    total_mismatched_fields += mismatched_fields

                    if not table_match:
                        all_match = False

                    print(f"\n{table}: {'PASS' if table_match else 'DIFFERENCES FOUND'}")
                    print(
                        f"  SQLite rows: {len(source_rows)} | "
                        f"Supabase rows: {len(destination_rows)}"
                    )
                    print(f"  Missing rows in Supabase: {len(missing_keys)}")
                    print(f"  Extra rows in Supabase: {len(extra_keys)}")
                    print(f"  Rows with differing fields: {mismatched_rows}")
                    print(f"  Differing field values: {mismatched_fields}")

                    if mismatch_columns:
                        print("  Columns with differences: " + ", ".join(sorted(mismatch_columns)))
                        for key, col, src_value, dst_value in examples:
                            print(f"    Example key={key}, column={col}")
                            print(f"      SQLite:   {src_value!r}")
                            print(f"      Supabase: {dst_value!r}")

        print("\n" + "=" * 76)
        print(f"SQLite source rows checked: {total_source_rows}")
        print(f"Supabase destination rows checked: {total_destination_rows}")
        print(f"Rows with content differences: {total_mismatched_rows}")
        print(f"Field-value differences: {total_mismatched_fields}")

        if all_match:
            print("RESULT: ALL 17 TABLES MATCH — counts, keys and normalized column values.")
        else:
            print("RESULT: DIFFERENCES FOUND — do not migrate, overwrite or delete data.")

        print("READ ONLY: no schema or records were changed.")

    finally:
        source.close()


if __name__ == "__main__":
    main()
