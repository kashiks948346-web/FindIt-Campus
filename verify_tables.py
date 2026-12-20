
import tomllib
from pathlib import Path
import psycopg

secrets_path = Path(".streamlit/secrets.toml")

with open(secrets_path, "rb") as file:
    secrets = tomllib.load(file)

with psycopg.connect(secrets["DATABASE_URL"]) as conn:
    with conn.cursor() as cursor:
        cursor.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """)

        tables = cursor.fetchall()

        print("Tables created:", len(tables))
        for table in tables:
            print("-", table[0])
