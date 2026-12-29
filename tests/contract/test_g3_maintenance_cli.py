"""Retired maintenance CLI subcommands stay removed from the public CLI."""

import pytest

from company_wiki.source_catalog import catalog_command as cli

RETIRED = (
    "focus-cleanup",
    "archive-retired-evidence",
    "prune-retired-evidence",
    "duplicate-preview",
    "duplicate-recycle",
    "duplicates",
)


def test_help_omits_retired_maintenance_subcommands(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--help"])
    assert caught.value.code == 0
    help_text = capsys.readouterr().out
    assert all(name not in help_text for name in RETIRED)
    assert "confirmation-token" not in help_text


def test_current_command_still_rejects_unknown_flags(tmp_path):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--config", str(tmp_path / "absent"), "status", "--typo"])
    assert caught.value.code == 2
