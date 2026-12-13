"""Download the RBI pages listed in data/candidates.csv, once each.

    python -m app.fetch              download only what we don't have yet
    python -m app.fetch --refresh    download everything again

Each page is saved in data/raw. manifest.csv records where each file came from
and when, so loading can be repeated without contacting RBI.
"""

import csv
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError

CANDIDATES = Path("data/candidates.csv")
RAW_FOLDER = Path("data/raw")
MANIFEST = RAW_FOLDER / "manifest.csv"
DELAY_SECONDS = 6  # RBI blocks clients that send requests quickly
USER_AGENT = "fema-doc-manager/0.1"


def file_name(url: str) -> str:
    page_id = re.search(r"[?&]id=(\d+)", url, re.IGNORECASE).group(1)
    kind = "master_direction" if "MasDirections" in url else "notification"
    return f"{kind}_{page_id}.html"


def read_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(encoding="utf-8", newline="") as file:
        return {row["file"]: row for row in csv.DictReader(file)}


def write_manifest(rows: dict[str, dict]) -> None:
    with MANIFEST.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, ["file", "source_url", "fetched_at"])
        writer.writeheader()
        writer.writerows(rows[name] for name in sorted(rows))


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def main(refresh: bool) -> None:
    RAW_FOLDER.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest()
    with CANDIDATES.open(encoding="utf-8", newline="") as file:
        urls = [row["url"] for row in csv.DictReader(file)]
    if not refresh:
        urls = [
            url
            for url in urls
            if file_name(url) not in manifest
            or not (RAW_FOLDER / file_name(url)).exists()
        ]

    for number, url in enumerate(urls):
        if number > 0:
            time.sleep(DELAY_SECONDS)
        try:
            html = download(url)
        except (URLError, TimeoutError) as error:
            # Retrying during a block can extend it, so stop. Pages already
            # saved are in the manifest, and the next run continues from here.
            sys.exit(f"Stopped at {url}: {error}. Wait a while, then run again.")
        name = file_name(url)
        (RAW_FOLDER / name).write_bytes(html)
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        manifest[name] = {"file": name, "source_url": url, "fetched_at": fetched_at}
        write_manifest(manifest)
        print(f"saved {name}")
    print(f"{len(urls)} downloaded, {len(manifest)} pages in data/raw")


if __name__ == "__main__":
    main(refresh="--refresh" in sys.argv[1:])
