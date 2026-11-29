"""Exercise real concurrent parameter binding on the owned read-only connection."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from threading import Barrier

from company_wiki.catalog_storage import ReadOnlyCatalogSession


def test_shared_read_session_consumes_each_statement_with_its_parameters(tmp_path: Path):
    database = tmp_path / "values.sqlite"
    workers = 16
    with closing(sqlite3.connect(database)) as seed, seed:
        seed.execute("CREATE TABLE observed (position INTEGER, fragment TEXT)")
        seed.executemany(
            "INSERT INTO observed VALUES (?, ?)",
            ((position, fragment) for position in range(workers) for fragment in ("left", "right")),
        )

    start = Barrier(workers)
    with ReadOnlyCatalogSession(database, timeout=5, snapshot=True) as reader:
        def verify(position: int) -> None:
            start.wait(timeout=15)
            for _ in range(120):
                row = reader.fetchone(
                    "SELECT position, fragment FROM observed WHERE position=? ORDER BY fragment",
                    (position,),
                )
                assert row is not None and tuple(row) == (position, "left")
                rows = reader.fetchall(
                    "SELECT position, fragment FROM observed WHERE position=? ORDER BY fragment",
                    (position,),
                )
                assert [tuple(row) for row in rows] == [(position, "left"), (position, "right")]

        with ThreadPoolExecutor(max_workers=workers) as callers:
            list(callers.map(verify, range(workers)))
