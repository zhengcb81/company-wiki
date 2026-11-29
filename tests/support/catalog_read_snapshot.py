"""Checks for catalog queries across SQLite's native read coordination."""

from pathlib import Path


def assert_persistent_files_unchanged(
    before: tuple[tuple[str, int, int, str], ...],
    after: tuple[tuple[str, int, int, str], ...],
    database_path: Path,
) -> None:
    old = {entry[0]: entry for entry in before}
    new = {entry[0]: entry for entry in after}
    wal, shm = database_path.name + "-wal", database_path.name + "-shm"
    assert database_path.name in old
    assert new.keys() - old.keys() <= {wal, shm}
    assert old.keys() - new.keys() <= {shm}
    for name, identity in old.items():
        if name != shm:
            assert new[name] == identity
    if wal not in old and wal in new:
        # The native read can open a journal. It cannot append a commit.
        assert new[wal][1] == 0
