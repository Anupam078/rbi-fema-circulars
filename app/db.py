"""Database connection and tables.

Create the tables (safe to run more than once):
    python -m app.db
"""

import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

SCHEMA = Path(__file__).parent.parent / "sql" / "schema.sql"


def connect() -> psycopg.Connection:
    """Connect using the PG... settings in .env (see .env.example)."""
    load_dotenv()
    if not os.environ.get("PGDATABASE"):
        sys.exit("No database settings. Copy .env.example to .env and fill it in.")
    return psycopg.connect()    # psycopg reads PGHOST, PGUSER and the rest itself


def create_tables(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA.read_text(encoding="utf-8"))


if __name__ == "__main__":
    with connect() as connection:
        create_tables(connection)
    print("Tables are ready.")
