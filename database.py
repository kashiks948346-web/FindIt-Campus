"""Database routing facade for FindIt Campus.

The application, authentication, and matching modules import from `database`.
This facade routes those imports to the PostgreSQL backend while preserving
that existing import path. The original SQLite implementation is retained in
`database_sqlite.py` as a backup and is not modified by this file.
"""

from database_postgres import *  # noqa: F401,F403
