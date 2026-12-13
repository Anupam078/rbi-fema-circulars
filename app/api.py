"""A small read-only API over the stored documents.

    python -m uvicorn app.api:app

Then open http://127.0.0.1:8000/docs to try it in the browser.
"""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.db import connect

app = FastAPI(
    title="FEMA document search",
    description="Keyword search and date filters over RBI FEMA circulars, "
    "with the full version history of each document.",
)


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    """Send visitors of the bare address to the interactive API page."""
    return RedirectResponse("/docs")


class DocumentSummary(BaseModel):
    id: int
    reference_no: str | None
    series_no: str | None
    title: str
    issuer: str
    issue_date: date
    source_url: str
    version_number: int
    source_updated_on: date | None
    snippet: str | None  # matching passage; only filled in for keyword searches


class Version(BaseModel):
    version_number: int
    content_hash: str
    source_updated_on: date | None
    fetched_at: datetime
    extracted_text: str


class DocumentDetail(BaseModel):
    id: int
    reference_no: str | None
    series_no: str | None
    title: str
    issuer: str
    issue_date: date
    source_url: str
    first_seen_at: datetime
    last_checked_at: datetime
    versions: list[Version]  # newest first


def get_connection() -> Iterator[psycopg.Connection]:
    """Open a connection for one request and close it afterwards."""
    with connect() as conn:
        yield conn


Connection = Annotated[psycopg.Connection, Depends(get_connection)]


@app.get("/documents")
def search_documents(
    conn: Connection,
    q: Annotated[
        str | None,
        # PostgreSQL text cannot hold the null character, so reject it here.
        Query(max_length=200, pattern=r"^[^\x00]*$", description="Keywords"),
    ] = None,
    from_date: Annotated[date | None, Query(description="Issued on or after")] = None,
    to_date: Annotated[date | None, Query(description="Issued on or before")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[DocumentSummary]:
    """Search the latest version of each document. All filters are optional."""
    if from_date and to_date and from_date > to_date:
        raise HTTPException(422, "from_date must not be after to_date")

    snippet = "NULL"
    order = "d.issue_date DESC, d.id DESC"
    # Search only current text: skip a version if a newer one exists.
    conditions = [
        """NOT EXISTS (SELECT 1 FROM document_versions newer
                       WHERE newer.document_id = v.document_id
                         AND newer.version_number > v.version_number)"""
    ]
    if q and q.strip():
        query = "websearch_to_tsquery('english', %(q)s)"
        conditions.append(f"v.search_vector @@ {query}")
        snippet = (
            f"ts_headline('english', v.extracted_text, {query},"
            " 'StartSel=**, StopSel=**, MaxFragments=1, MaxWords=30')"
        )
        order = f"ts_rank(v.search_vector, {query}) DESC, {order}"
    if from_date:
        conditions.append("d.issue_date >= %(from_date)s")
    if to_date:
        conditions.append("d.issue_date <= %(to_date)s")

    # Only fixed text from this file is joined into the SQL. User input always
    # goes through %(name)s parameters, so it cannot change the query.
    sql = f"""
        SELECT d.id, d.reference_no, d.series_no, d.title, d.issuer, d.issue_date,
               d.source_url, v.version_number, v.source_updated_on,
               {snippet} AS snippet
        FROM documents d
        JOIN document_versions v ON v.document_id = d.id
        WHERE {" AND ".join(conditions)}
        ORDER BY {order}
        LIMIT %(limit)s
    """
    values = {"q": q, "from_date": from_date, "to_date": to_date, "limit": limit}
    return conn.cursor(row_factory=dict_row).execute(sql, values).fetchall()


@app.get("/documents/{document_id}")
def get_document(conn: Connection, document_id: int) -> DocumentDetail:
    """One document with the full text of every stored version."""
    cursor = conn.cursor(row_factory=dict_row)
    document = cursor.execute(
        "SELECT * FROM documents WHERE id = %s", [document_id]
    ).fetchone()
    if document is None:
        raise HTTPException(404, "Document not found")
    versions = cursor.execute(
        """SELECT version_number, content_hash, source_updated_on, fetched_at,
                  extracted_text
           FROM document_versions WHERE document_id = %s
           ORDER BY version_number DESC""",
        [document_id],
    ).fetchall()
    return {**document, "versions": versions}
