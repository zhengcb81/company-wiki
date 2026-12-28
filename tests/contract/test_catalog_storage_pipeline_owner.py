"""Contract for read-only catalog storage reader resource cleanup."""
import sqlite3

import pytest

from company_wiki.source_catalog.reader import ReadOnlyCatalogReader
from company_wiki.source_catalog.store import CatalogStore


def test_reader_closes_sqlite_if_identity_function_registration_fails(tmp_path, monkeypatch):
    database = tmp_path / "catalog.sqlite3"
    CatalogStore(database)
    original_connect = sqlite3.connect
    closed = []

    class TrackedConnection(sqlite3.Connection):
        def create_function(self, *_args, **_kwargs):
            raise sqlite3.OperationalError("identity function registration failed")

        def close(self):
            closed.append(self)
            super().close()

    def observed_connect(*args, **kwargs):
        return original_connect(*args, factory=TrackedConnection, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", observed_connect)
    with pytest.raises(sqlite3.OperationalError, match="identity function registration failed"):
        ReadOnlyCatalogReader(database)
    assert len(closed) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        closed[0].execute("SELECT 1")
