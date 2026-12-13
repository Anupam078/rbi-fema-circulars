"""Load the saved pages into PostgreSQL. Running it again adds no copies.

    python -m app.load
"""

import sys
from collections import Counter
from datetime import datetime

import psycopg

from app.db import connect
from app.fetch import RAW_FOLDER, read_manifest
from app.parser import ParsedDocument, ParseError, parse_document

# New document: insert it. Known document: keep the row, and only move
# last_checked_at forward, to the time we last downloaded the page.
SAVE_DOCUMENT = """
    INSERT INTO documents (identity_key, issuer, reference_no, series_no, title,
                           issue_date, source_url, first_seen_at, last_checked_at)
    VALUES (%(identity_key)s, %(issuer)s, %(reference_no)s, %(series_no)s, %(title)s,
            %(issue_date)s, %(source_url)s, %(fetched_at)s, %(fetched_at)s)
    ON CONFLICT (identity_key) DO UPDATE
        SET last_checked_at = GREATEST(documents.last_checked_at,
                                       EXCLUDED.last_checked_at)
    RETURNING id
"""

# New text: insert it with the next version number. Known text: do nothing.
SAVE_VERSION = """
    INSERT INTO document_versions (document_id, version_number, content_hash,
                                   extracted_text, source_updated_on, fetched_at)
    SELECT %(document_id)s, COALESCE(MAX(version_number), 0) + 1, %(content_hash)s,
           %(extracted_text)s, %(source_updated_on)s, %(fetched_at)s
    FROM document_versions
    WHERE document_id = %(document_id)s
    ON CONFLICT (document_id, content_hash) DO NOTHING
    RETURNING version_number
"""


def save(
    conn: psycopg.Connection, doc: ParsedDocument, source_url: str, fetched_at: datetime
) -> str:
    """Save one document. Returns 'new', 'changed' or 'unchanged'."""
    values = {**vars(doc), "source_url": source_url, "fetched_at": fetched_at}
    # One transaction: both rows are saved, or neither is. The first statement
    # also locks the document row, so two loaders cannot pick the same version.
    with conn.transaction():
        document_id = conn.execute(SAVE_DOCUMENT, values).fetchone()[0]
        version = conn.execute(
            SAVE_VERSION, {**values, "document_id": document_id}
        ).fetchone()
    if version is None:
        return "unchanged"
    return "new" if version[0] == 1 else "changed"


def main() -> None:
    manifest = read_manifest()
    if not manifest:
        sys.exit("No saved pages. Run: python -m app.fetch")

    results = Counter()
    with connect() as conn:
        conn.autocommit = True      # each save() commits its own transaction
        for name, row in manifest.items():
            try:
                doc = parse_document((RAW_FOLDER / name).read_bytes())
            except (ParseError, OSError) as error:
                result = "failed"
                print(f"failed     {name}: {error}")
            else:
                fetched_at = datetime.fromisoformat(row["fetched_at"])
                result = save(conn, doc, row["source_url"], fetched_at)
                print(f"{result:10} {doc.identity_key}")
            results[result] += 1

        documents = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
        versions = conn.execute("SELECT count(*) FROM document_versions").fetchone()[0]

    print(", ".join(f"{count} {result}" for result, count in results.items()))
    print(f"Database now has {documents} documents and {versions} versions.")
    if results["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
