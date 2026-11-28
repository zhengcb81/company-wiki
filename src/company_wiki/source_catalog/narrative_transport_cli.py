"""Compatibility executable for deployed narrative reader commands.

The narrative read command is composed in the automation application layer.
This historical module path supports execution via ``python -m`` only.
"""

if __name__ == "__main__":
    from company_wiki.app.cli import narrative_read as main

    raise SystemExit(main())
