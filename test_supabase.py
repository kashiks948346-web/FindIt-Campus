
from pathlib import Path
import tomllib
import psycopg

secrets_path = Path(__file__).parent / ".streamlit" / "secrets.toml"

with open(secrets_path, "rb") as file:
    secrets = tomllib.load(file)

database_url = secrets["DATABASE_URL"]

try:
    with psycopg.connect(
        database_url,
        connect_timeout=20,
        sslmode="require"
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT version();")
            result = cursor.fetchone()

            print("Supabase connection successful!")
            print("PostgreSQL is responding.")
            print("Database version:", result[0].split(",")[0])

except Exception as error:
    print("Connection failed.")
    print("Error type:", type(error).__name__)
    print("Error:", str(error)[:300])
