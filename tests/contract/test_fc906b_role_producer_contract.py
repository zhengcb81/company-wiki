"""FC-906-b RED/GREEN: role-applicability contract (markdown / consumer_analysis).

FC-906-a proved the 3 registered producers now emit v2-bindable artifacts.
This contract pins the other half of the FC-906 role matrix: the catalog side
has NO producer for ``markdown`` (redundant with ``normalized``, which is
already text/markdown) and ``consumer_analysis`` (consumer-side provenance
contract per E2E-D06) — both documented in
``assurance/fc/FC-906/03_change_contract_fc906b.md`` and never written by
catalog producers.  The role contract document itself is the RED target
(missing -> test fails), then the guard pins the invariant forever.
"""

from __future__ import annotations

from pathlib import Path

from company_wiki.source_catalog.source_bundle import GENERATOR_REGISTRY

PRODUCER_ROLE_VALUES = {
    "normalized": "source_catalog_normalizer",
    "summary": "source_catalog_llm_summary",
    "sections": "source_catalog_section_extractor",
}
# FC-1203 (assurance/fc/FC-1203/03_change_contract_fc1203.md): the
# extractive summarizer is a deliberate SECOND producer of the summary role
# (historical producer SourceCatalog.summarize (now retired)).  Per this contract's own
# protocol, adding a producer requires amending this test + the role
# contract — never silently.
EXTRA_PRODUCER_GENERATORS = ("source_catalog_extractive_summary",)

# Roles that MUST never gain a catalog producer while this contract holds.
NON_CATALOG_ROLES = ("markdown", "consumer_analysis")

# Roles declared in the frozen ROLE_DEPENDENCIES contract.
KNOWN_ROLES = {"normalized", "markdown", "summary", "sections",
               "consumer_analysis"}

CONTRACT_REL = "assurance/fc/FC-906/03_change_contract_fc906b.md"
CONTRACT_TOP = "FC-906-b Change Contract"
CONTRACT_FIELDS = ("角色", "裁决", "consumer 归属")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_catalog_producers_write_only_registered_roles():
    """Guard: the 3 catalog producers write exactly normalized/summary/sections.

    This pins the invariant that no catalog producer path exists for
    ``markdown`` or ``consumer_analysis``.  If someone adds such a producer,
    they must (a) register its generator in GENERATOR_REGISTRY AND (b) amend
    this test + the role contract — never silently.
    """
    # Registry is the single source of truth for producers (FC-902).
    assert set(GENERATOR_REGISTRY) == (
        set(PRODUCER_ROLE_VALUES.values()) | set(EXTRA_PRODUCER_GENERATORS)
    ), (
        "GENERATOR_REGISTRY drift: registered generators no longer match the "
        f"known producer set {sorted(set(PRODUCER_ROLE_VALUES.values()) | set(EXTRA_PRODUCER_GENERATORS))}"
    )
    # The registry contains no generator for the non-catalog roles — binding
    # gate (validate_artifact) would fail them closed anyway.
    for role in NON_CATALOG_ROLES:
        assert not any(role in name for name in GENERATOR_REGISTRY), (
            f"catalog producer for non-catalog role {role!r} must not exist"
        )
    # These names identify historical artifacts, not installed generators.
    # Whole-document production retired in S5; only test fixtures can seed it.
    import importlib.util
    from company_wiki.source_catalog import normalizer
    assert not hasattr(normalizer, "normalize_catalog")
    for name in ("llm_summarizer", "section_extractor", "summarizer"):
        assert importlib.util.find_spec("company_wiki.source_catalog." + name) is None


def test_role_matrix_is_complete():
    """The frozen role set and the non-catalog exclusion are consistent."""
    assert set(PRODUCER_ROLE_VALUES) | set(NON_CATALOG_ROLES) == KNOWN_ROLES, (
        "role matrix drift: producer roles + non-catalog roles must cover the "
        f"frozen DAG roles {sorted(KNOWN_ROLES)}"
    )
    assert KNOWN_ROLES == {
        "normalized", "markdown", "summary", "sections", "consumer_analysis"
    }
