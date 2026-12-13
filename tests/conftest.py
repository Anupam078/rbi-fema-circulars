"""Shared by the loader and API tests."""

import os

import pytest
from dotenv import load_dotenv

from app.db import connect, create_tables

load_dotenv()


@pytest.fixture
def conn():
    """A connection to empty temporary tables.

    They live in their own schema and are rolled back after each test, so your
    real tables are never touched.
    """
    if not os.environ.get("PGDATABASE"):
        pytest.skip("no database settings in .env")
    connection = connect()
    connection.execute("CREATE SCHEMA temporary_test")
    connection.execute("SET search_path TO temporary_test")
    create_tables(connection)
    yield connection
    connection.rollback()
    connection.close()
