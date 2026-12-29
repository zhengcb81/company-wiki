"""Behavioral regressions for the shared local file commit boundary."""

import os

import pytest


def test_atomic_body_failure_cleans_only_its_staging(tmp_path):
    from company_wiki._atomic_file import atomic_output

    destination = tmp_path / "metadata.json"
    destination.write_bytes(b"prior")
    foreign = tmp_path / "metadata.json.foreign.tmp"
    foreign.write_bytes(b"foreign")
    with pytest.raises(RuntimeError, match="serialization failed"):
        with atomic_output(destination) as stream:
            stream.write(b"partial")
            raise RuntimeError("serialization failed")
    assert destination.read_bytes() == b"prior"
    assert foreign.read_bytes() == b"foreign"
    assert set(tmp_path.iterdir()) == {destination, foreign}


def test_atomic_sync_is_caller_owned_opt_in(tmp_path, monkeypatch):
    from company_wiki._atomic_file import atomic_output

    sync_calls = []
    monkeypatch.setattr(os, "fsync", lambda descriptor: sync_calls.append(descriptor))
    for sync in (False, True):
        with atomic_output(tmp_path / "output", sync=sync) as stream:
            stream.write(b"complete")
    assert len(sync_calls) == 1
    assert (tmp_path / "output").read_bytes() == b"complete"
