"""Static contracts for cross-package source boundaries.

Cross-package communication is allowed through declared source contracts and
public value types. Importing a private implementation name or making a lower
layer depend on a higher implementation package is not a supported boundary.
"""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path

import pytest

from support.layer_boundary_scan import LayerBoundaries, literal_exports as _literal_exports, owner


SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src" / "company_wiki"
FEEDBACK_ROOT = SOURCE_ROOT.parents[1] / "tools" / "feedback_loop"
_BOUNDARIES = LayerBoundaries(SOURCE_ROOT, feedback_root=FEEDBACK_ROOT)


@lru_cache(maxsize=None)
def _scan(path: Path, tree: ast.AST):
    return _BOUNDARIES.scan(path, tree)


def _imports(path: Path, tree: ast.AST):
    return _scan(path, tree).imports


@lru_cache(maxsize=1)
def _parsed_production_python_files() -> tuple[tuple[Path, ast.AST], ...]:
    return tuple(
        (path, ast.parse(path.read_bytes(), filename=str(path)))
        for path in _BOUNDARIES.modules.values()
        if not path.name.startswith("test_")
    )


def test_boundary_scanner_catches_private_access_patterns():
    source_path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    cases = (
        "from company_wiki.source_catalog._impl import read_source",
        "from company_wiki.source_catalog.api import _read_source",
        "from company_wiki.source_catalog import api\napi._read_source()",
        "from company_wiki.source_catalog import api\ngetattr(api, '_read_source')()",
        "import company_wiki.source_catalog.api as source_api\nsource_api._read_source()",
        "from company_wiki.source_catalog import api\nname = '_read_source'\ngetattr(api, name)()",
        "from importlib import import_module\nMODULE = 'company_wiki.source_catalog._impl'\nimport_module(MODULE)",
    )

    for source in cases:
        violations = _scan(source_path, ast.parse(source)).violations
        assert violations, f"boundary scanner missed private access in: {source}"


def test_boundary_scanner_rejects_dynamic_code_execution():
    source_path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    cases = (
        "eval(\"__import__('company_wiki.source_catalog._impl')\")",
        "exec(\"from company_wiki.source_catalog import api; api._read_source()\")",
        "compile('from company_wiki.source_catalog import api', '<probe>', 'exec')",
        "import builtins\nbuiltins.eval(\"__import__('company_wiki.source_catalog._impl')\")",
        "from builtins import exec as run_code\nrun_code(\"pass\")",
        "__builtins__['exec'](\"pass\")",
        "import builtins\nbuiltins.__dict__['eval'](\"pass\")",
        "import builtins as runtime\nnamespace = runtime.__dict__\nnamespace['compile']('pass', '<probe>', 'exec')",
        "import builtins\nvars(builtins)['exec'](\"pass\")",
        "__builtins__.get('exec')(\"pass\")",
        "import builtins\nbuiltins.__dict__.get('compile')('pass', '<probe>', 'exec')",
        "globals()['__builtins__']['eval'](\"pass\")",
        "vars()['__builtins__']['eval'](\"pass\")",
        "globals().get('__builtins__').get('exec')(\"pass\")",
        "locals().get('__builtins__')['compile']('pass', '<probe>', 'exec')",
    )
    for source in cases:
        violations = _scan(source_path, ast.parse(source)).violations
        assert any("dynamic code execution" in item for item in violations), violations


def test_boundary_scanner_rejects_undeclared_module_attributes():
    source_path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    cases = (
        "import company_wiki.source_catalog.narrative_evidence as source_api\nsource_api.not_exported()",
        "from company_wiki.source_catalog import narrative_evidence as source_api\nsource_api.not_exported()",
        "import company_wiki.source_catalog.narrative_evidence as source_api\ngetattr(source_api, 'not_exported')()",
        "import company_wiki.document_understanding.operating_states.patterns as du_patterns\ndu_patterns.COURTESY.search('text')",
        "from importlib import import_module\nsource_api = import_module('company_wiki.source_catalog.narrative_evidence')\nsource_api.not_exported()",
        "import importlib as loader\nMODULE = 'company_wiki.source_catalog.narrative_evidence'\nsource_api = loader.import_module(MODULE)\ngetattr(source_api, 'not_exported')()",
    )
    for source in cases:
        violations = _scan(source_path, ast.parse(source)).violations
        assert violations, f"boundary scanner missed undeclared module API use in: {source}"

    import_metadata = (
        "import company_wiki.source_catalog.narrative_evidence as source_api\n"
        "getattr(source_api, '__name__')"
    )
    assert not _scan(source_path, ast.parse(import_metadata)).violations
    private_import = (
        "from company_wiki.document_understanding.operating_states.patterns "
        "import COURTESY"
    )
    assert _scan(source_path, ast.parse(private_import)).violations


@pytest.mark.parametrize(
    "source, expected",
    [
        ("from company_wiki import document_understanding as du\n"
         "du._implementation()", "_implementation"),
        ("from .. import document_understanding as du\n"
         "du._implementation()", "_implementation"),
        ("from .. import document_understanding as du\n"
         "alias = du\nalias._implementation()", "_implementation"),
        ("from importlib import import_module as load\n"
         "load('..document_understanding', __package__)._implementation()", "_implementation"),
        ("from importlib import import_module\nloader = import_module\n"
         "du = loader(name='company_wiki.document_understanding')\n"
         "from builtins import getattr as attr\nattr(du, '_implementation')", "_implementation"),
        ("__import__('company_wiki', fromlist=['document_understanding'])"
         ".document_understanding._implementation()", "_implementation"),
        ("import sys\nsys.modules['company_wiki.document_understanding']._implementation()",
         "_implementation"),
        ("from company_wiki import document_understanding as du\ndu.__path__", "__path__"),
        ("from company_wiki import document_understanding as du\n"
         "getattr(du, '__file__', None)", "__file__"),
        ("from company_wiki import document_understanding as du\n"
         "du.__dict__['_implementation']", "__dict__"),
        ("from company_wiki import document_understanding as du\n"
         "vars(du)['_implementation']", "vars"),
        ("from company_wiki import document_understanding as du\n"
         "modules = {'engine': du}\nfor module in modules.values():\n    module.__file__",
         "module object"),
        ("from company_wiki import document_understanding as du\n"
         "fingerprint(du)", "module object"),
        ("import company_wiki as root\nroot.__dict__['document_understanding']",
         "__dict__"),
        ("from company_wiki import __dict__ as registry\nregistry['document_understanding']",
         "__dict__"),
        ("import company_wiki as root\nvars(root)['document_understanding']", "vars"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return lambda: du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine(condition):\n    return du if condition else None", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine(condition):\n    return [du if condition else None]", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return [du for _ in (0,)]", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return {0: du for _ in (0,)}", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return {du for _ in (0,)}", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return (du for _ in (0,))", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return du or None", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return True and du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine(condition):\n    return lambda: du if condition else None", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    yield du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine(condition):\n    yield du if condition else None", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    yield from du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    return (alias := du)", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def engine(condition):\n    alias = du if condition else None\n    return alias._implementation()",
         "_implementation"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    [(alias := du) and 0 for _ in (0,)]\n    return alias._implementation()",
         "_implementation"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    alias = du\n    [(alias := None) and 0 for _ in ()]\n"
         "    return alias._implementation()", "_implementation"),
        ("from company_wiki import document_understanding as du\n"
         "def engine():\n    [0 for du in ()]\n    return du", "module object"),
        ("from importlib import import_module as load\n"
         "def engine():\n    return load('company_wiki.document_understanding')", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "owner._engine = du", "module object"),
        ("from company_wiki import document_understanding as du\n"
         "def caller(engine=du):\n    return engine._implementation()", "module object"),
        ("from importlib import import_module as load\n"
         "root = 'company_wiki'\nload(f'{root}.document_understanding')._implementation()",
         "_implementation"),
        ("import inspect as introspection\nfrom company_wiki import document_understanding as du\n"
         "introspection.getsourcefile(du)", "inspect.getsourcefile"),
    ],
)
def test_boundary_scanner_resolves_indirect_cross_layer_access(source, expected):
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    violations = _scan(path, ast.parse(source)).violations
    assert any(expected in item for item in violations), violations


def test_boundary_scanner_does_not_mix_local_aliases_across_functions():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki import document_understanding as engine

def first(engine):
    return engine._internal()

def second():
    from company_wiki.automation import models as engine
    return engine._internal()

def third():
    return engine._internal()
"""
    assert _scan(path, ast.parse(source)).violations == (
        "automation/_boundary_probe.py:12: private attribute company_wiki.document_understanding._internal",
    )


def test_boundary_scanner_allows_passing_a_published_callable_as_a_port():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki import document_understanding as du
configure(understand=du.understand_units)
"""
    assert not _scan(path, ast.parse(source)).violations


def test_boundary_scanner_allows_lambda_parameter_shadowing_imported_module():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki import document_understanding as du
identity = lambda du: du
"""
    assert not _scan(path, ast.parse(source)).violations


def test_boundary_scanner_preserves_comprehension_scope_and_truthy_short_circuit():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki import document_understanding as du

def engine():
    return None and du

def second():
    return True or du
"""
    assert not _scan(path, ast.parse(source)).violations


def test_boundary_scanner_allows_public_member_in_conditional_result():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki import document_understanding as du

def engine(condition):
    return du.understand_units if condition else None
"""
    assert not _scan(path, ast.parse(source)).violations


@pytest.mark.parametrize(
    "source,private_name",
    [
        ("catalog = SourceCatalog(config)\nalias = catalog\nalias._store", "_store"),
        ("def run(catalog: 'SourceCatalog'):\n    return getattr(catalog, '_store')", "_store"),
        ("catalog: SourceCatalog | None = catalog_factory()\ncatalog._store", "_store"),
        ("class Runner:\n"
         "    def run(self):\n        return self.catalog._store\n"
         "    def __init__(self, catalog: SourceCatalog):\n        self.catalog = catalog", "_store"),
        ("class Runner:\n    catalog: SourceCatalog\n"
         "    def run(self):\n        return self.catalog._store", "_store"),
        ("import sys\nregistry = sys.modules\n"
         "registry[SourceCatalog.__module__]._implementation()", "_implementation"),
        ("from importlib import import_module\n"
         "import_module(SourceCatalog.__module__)._implementation()", "_implementation"),
        ("reader = SourceCatalog(config).open_narrative_artifact_reader()\nreader._reader", "_reader"),
        ("SourceCatalog(config).open_narrative_artifact_store()._catalog", "_catalog"),
        ("catalog = SourceCatalog(config)\nports = [catalog]\nports[0]._store", "_store"),
        ("(catalog,) = (SourceCatalog(config),)\ncatalog._store", "_store"),
    ],
)
def test_boundary_scanner_rejects_foreign_instance_and_definition_bypasses(source, private_name):
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = "from company_wiki.source_catalog import SourceCatalog\n" + source
    violations = _scan(path, ast.parse(source)).violations
    assert any(private_name in item for item in violations), violations


def test_boundary_scanner_allows_opaque_ports_and_local_fields():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = """
from company_wiki.source_catalog import SourceCatalog

class Runner:
    def __init__(self, catalog: SourceCatalog):
        self._catalog = catalog
        self._local_state = []

    def run(self):
        return self._catalog.open_source_reader(), self._local_state

def unrelated(catalog):
    return catalog._local_cache
"""
    assert not _scan(path, ast.parse(source)).violations


def test_unannotated_parameter_with_known_foreign_default_keeps_its_owner():
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    source = (
        "from company_wiki.source_catalog import SourceCatalog\n"
        "def run(catalog=SourceCatalog(config)):\n"
        "    return catalog._store"
    )
    assert any("private attribute" in item and "._store" in item
               for item in _scan(path, ast.parse(source)).violations)


@pytest.mark.parametrize("source", [
    "import src.company_wiki.source_catalog.api as owner\nowner._read_source()",
    "import src.company_wiki.source_catalog.api\nsrc.company_wiki.source_catalog.api._read_source()",
    "from src import company_wiki as cwp\ncwp.source_catalog.api._read_source()",
    "from importlib import import_module\nimport_module('src.company_wiki.source_catalog.api')._read_source()",
    "import sys\nsys.modules['src.company_wiki.source_catalog.api']._read_source()",
])
def test_src_namespace_alias_resolves_to_the_same_owner(source):
    path = SOURCE_ROOT / "automation" / "_boundary_probe.py"
    result = _scan(path, ast.parse(source))
    assert any("private attribute company_wiki.source_catalog.api._read_source" in item
               for item in result.violations)


def test_feedback_host_code_uses_the_same_public_contract():
    path = FEEDBACK_ROOT / "_boundary_probe.py"
    wrong = ast.parse("from company_wiki.source_catalog.api import _read_source")
    right = ast.parse("from company_wiki.diagnostic_logging import diagnostic_log")
    assert any("private attribute" in item for item in _scan(path, wrong).violations)
    assert not _scan(path, right).violations


@pytest.mark.parametrize(("access", "diagnostic"), [
    ("registry._implementation()", "private attribute"),
    ("getattr(registry, setting)()", "dynamic attribute"),
    ("configure(provider=registry)", "module object"),
    ("vars(registry)", "reads implementation"),
])
def test_distinct_owned_subpackages_share_public_members(access, diagnostic):
    source = ast.parse(
        "from company_wiki.document_understanding.profiles import registry\n"
        + access
    )
    adjacent = SOURCE_ROOT / "document_understanding" / "operating_states" / "_boundary_probe.py"
    sibling = SOURCE_ROOT / "document_understanding" / "profiles" / "_boundary_probe.py"
    assert any(diagnostic in item for item in _scan(adjacent, source).violations)
    assert not _scan(sibling, source).violations
    public = ast.parse(
        "from company_wiki.document_understanding.profiles import registry\n"
        "configure(provider=registry.decision_inventory_inputs)"
    )
    assert not _scan(adjacent, public).violations


def test_shared_leaf_depends_on_contract_values_and_assembly_owns_runtime():
    leaf = SOURCE_ROOT / "leaf_probe.py"
    runtime = ast.parse("from company_wiki.source_catalog import SourceCatalog")
    contract = ast.parse("from company_wiki.source_contract import SourceRef")
    entry = SOURCE_ROOT / "public_read.py"
    assert any("shared" in item for item in _scan(leaf, runtime).violations)
    assert not _scan(leaf, contract).violations
    assert not _scan(entry, ast.parse(entry.read_bytes())).violations
    assert _BOUNDARIES.runtime_import_cycles() == ()


def test_runtime_cycle_diagnostic_is_stable_and_ignores_type_only_imports(tmp_path):
    root = tmp_path / "company_wiki"
    root.mkdir()
    (root / "a.py").write_text("from . import b\n", encoding="utf-8")
    (root / "b.py").write_text("def late():\n    from . import a\n", encoding="utf-8")
    (root / "c.py").write_text(
        "from typing import TYPE_CHECKING as hint_only\nfrom . import a\n"
        "if not hint_only:\n    pass\nelse:\n    from . import d\n", encoding="utf-8",
    )
    (root / "d.py").write_text(
        "from . import c\nif __name__ == '__main__':\n    from . import e\n", encoding="utf-8",
    )
    (root / "e.py").write_text("from . import d\n", encoding="utf-8")
    expected = (("company_wiki.a", "company_wiki.b"),)
    rules = LayerBoundaries(root)
    assert rules.runtime_import_cycles() == expected
    assert rules.runtime_import_cycles() == expected


@pytest.mark.parametrize(
    "source",
    [
        "from .. import document_understanding as du",
        "import importlib as loader\nloader.import_module('company_wiki.document_understanding')",
        "from importlib import import_module as load\nload('..document_understanding', __package__)",
        "__import__('company_wiki', fromlist=['document_understanding'])",
        "import sys\nsys.modules.get('company_wiki.document_understanding')",
    ],
)
def test_direction_checks_see_imports_through_namespace_and_loaders(source):
    path = SOURCE_ROOT / "document_normalization" / "_boundary_probe.py"
    assert any(
        module == "company_wiki.document_understanding"
        for _, module, _, _ in _imports(path, ast.parse(source))
    )


def test_cross_package_names_are_declared_by_the_provider_public_api():
    violations = []
    for path, tree in _parsed_production_python_files():
        violations.extend(_scan(path, tree).violations)

    assert not violations, "cross-package imports bypass the provider's public API:\n" + "\n".join(violations[:120])


@pytest.mark.parametrize(
    "layer,forbidden",
    [
        ("source_contract", {"catalog_storage", "document_model", "document_normalization", "document_understanding",
                             "narrative_artifact_contract", "parser_adapters", "projection", "source_catalog", "automation"}),
        ("document_model", {"catalog_storage", "document_normalization", "document_understanding",
                            "narrative_artifact_contract", "parser_adapters", "projection", "source_catalog", "automation"}),
        ("narrative_artifact_contract", {"app", "automation", "catalog_storage", "document_normalization",
                                         "document_understanding", "parser_adapters", "projection", "source_catalog"}),
        ("catalog_storage", {"app", "automation", "source_catalog", "projection", "parser_adapters",
                             "document_normalization", "document_understanding"}),
        ("document_normalization", {"document_understanding", "projection", "source_catalog", "automation"}),
        ("document_understanding", {"document_normalization", "projection", "source_catalog", "automation", "parser_adapters"}),
        ("parser_adapters", {"document_understanding", "projection", "source_catalog", "automation"}),
        ("projection", {"app", "automation", "source_catalog"}),
        ("source_catalog", {"automation"}),
    ],
)
def test_dependencies_follow_layer_ownership(layer, forbidden):
    violations = [
        f"{relative}:{line}: {module} {names}"
        for path, tree in _parsed_production_python_files()
        if owner(_BOUNDARIES.module_name(path)) == layer
        for relative in [_BOUNDARIES.relative_path(path)]
        for _, module, names, line in _imports(path, tree)
        if owner(module) in forbidden
    ]
    assert not violations, "\n".join(violations)


def test_production_uses_canonical_owners_instead_of_upward_compatibility_shims():
    shims = {
        "company_wiki.source_catalog.narrative_transport_cli": set(),
        "company_wiki.source_contract.announcement_cli": set(),
        "company_wiki.source_contract.announcement_collector": set(),
        "company_wiki.document_understanding.decision_inventory": set(),
        "company_wiki.document_understanding.pdf_table_observations": set(),
        "company_wiki.document_normalization.pdf_table_observations": set(),
        "company_wiki.document_normalization.pdf_table_observations.adapter": {
            "document_normalization/pdf_table_observations/__init__.py",
        },
    }
    violations = []
    for path, tree in _parsed_production_python_files():
        relative = _BOUNDARIES.relative_path(path)
        for _, module, _, line in _imports(path, tree):
            if module in shims and relative not in shims[module]:
                violations.append(f"{relative}:{line}: {module}")
    assert not violations, "\n".join(violations)


def test_source_qa_scope_uses_the_operating_state_public_qualifier_contract():
    path = SOURCE_ROOT / "source_catalog" / "narrative_qa_scopes.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    imports = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "company_wiki.document_understanding.operating_states"
    ]
    imported_names = {alias.name for node in imports for alias in node.names}
    assert "classify_qualifiers" in imported_names
    assert not any(
        isinstance(node, ast.ImportFrom)
        and node.module == "company_wiki.document_understanding.operating_states.patterns"
        for node in ast.walk(tree)
    ), "source QA scope may use DU decisions, not DU regex tables"


def test_source_catalog_uses_discourse_observation_protocol_not_du_regex_objects():
    path = SOURCE_ROOT / "source_catalog" / "narrative_source_context.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "company_wiki.document_understanding"
        for alias in node.names
    }
    assert "observe_source_discourse" in imported
    assert not any(
        isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith(
            "company_wiki.document_understanding.operating_states.patterns"
        )
        for node in ast.walk(tree)
    ), "source catalog consumes a DU observation, not its regex implementation"

    assert _literal_exports(
        SOURCE_ROOT / "document_understanding" / "operating_states" / "patterns.py"
    ) == set(), "operating-state regex tables are not a cross-layer API"


def test_source_acquisition_flow_does_not_construct_automation_requests():
    path = SOURCE_ROOT / "source_catalog" / "official_source_flow.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    violations = []
    for caller, module_name, _, line in _imports(path, tree):
        if module_name.startswith("company_wiki.automation"):
            violations.append(f"{line}:{module_name}")

    assert not violations, "source acquisition must emit source values, not own AUTO request DTOs:\n" + "\n".join(violations)


def test_source_parser_routing_is_owned_by_source_catalog():
    path = SOURCE_ROOT / "source_catalog" / "narrative_formats.py"
    assert path.is_file(), "source parser identity belongs to source_catalog"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    violations = [
        f"{node.lineno}:{node.module}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("company_wiki.automation")
    ]
    exports = _literal_exports(path)

    assert not violations, "source parser routing cannot depend on AUTO:\n" + "\n".join(violations)
    assert exports is not None and {"NORMALIZED_MIME_TYPES", "parser_component", "source_class_for"} <= exports


def test_automation_parser_route_is_only_a_compatibility_reexport():
    from company_wiki.automation import narrative_formats as compatibility
    from company_wiki.source_catalog import narrative_formats as owner

    for name in owner.__all__:
        assert getattr(compatibility, name) is getattr(owner, name)


def test_selection_algorithm_identity_uses_owner_bytes_without_loading_runtime():
    from hashlib import sha256
    import os
    import subprocess
    import sys

    from company_wiki.source_catalog.narrative_selection import selection_algorithm_sha256
    from company_wiki.wire_json import canonical_json_hash

    selector = "company_wiki.source_catalog.narrative_selection"
    owner_path = SOURCE_ROOT / "source_catalog" / "narrative_selection.py"
    owner_exports = _literal_exports(owner_path)
    assert owner_exports is not None and "selection_algorithm_sha256" in owner_exports
    digest = sha256(owner_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert selection_algorithm_sha256() == digest
    expected = "source-usability/4+" + canonical_json_hash({selector: digest})

    # Verify the public provenance operation in a cold process. It must use
    # the same installed bytes as the owner without initializing the selector.
    program = """
import sys
from company_wiki.source_catalog.reading_provenance import source_usability_version

selector, expected = sys.argv[1:]
assert selector not in sys.modules
assert source_usability_version(None) == expected
assert selector not in sys.modules
"""
    checkout = SOURCE_ROOT.parents[1]
    result = subprocess.run(
        [sys.executable, "-B", "-c", program, selector, expected],
        cwd=checkout,
        env={**os.environ, "PYTHONPATH": str(checkout / "src")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr


def test_pdf_identity_ports_keep_the_native_component_keys_and_hashes():
    from company_wiki.document_understanding.geometry_intent import contracts, planner, reading
    from company_wiki.document_understanding.profiles import geometry_policy
    from company_wiki.document_understanding.reading_identity import pdf_reading_algorithm_hashes
    from company_wiki.implementation_identity import code_sha256

    assert pdf_reading_algorithm_hashes() == {
        module.__name__: code_sha256(module.__file__)
        for module in (reading, planner, contracts, geometry_policy)
    }


def test_narrative_read_cli_is_owned_by_application_layer():
    cli_path = SOURCE_ROOT / "automation" / "narrative_read_command.py"
    source_path = SOURCE_ROOT / "source_catalog" / "narrative_transport_cli.py"
    assert cli_path.is_file(), "cross-package narrative transport belongs at the application edge"
    exports = _literal_exports(cli_path)
    assert exports is not None and {"main", "dispatch_transport_request"} <= exports

    # Deployed RF versions invoke the old executable module. The historical
    # path can forward only on execution. Importing it must load no runtime.
    tree = ast.parse(source_path.read_bytes())
    if ast.get_docstring(tree):
        del tree.body[0]
    forwarding = ast.parse("""
if __name__ == "__main__":
    from company_wiki.app.cli import narrative_read as main
    raise SystemExit(main())
""")
    assert ast.dump(tree) == ast.dump(forwarding)

    project = SOURCE_ROOT.parents[1] / "pyproject.toml"
    assert 'company-wiki-narrative-read = "company_wiki.automation.narrative_transport_cli:main"' in project.read_text(
        encoding="utf-8",
    )
    from company_wiki.app.cli import narrative_read
    from company_wiki.automation.narrative_transport_cli import main

    assert main is narrative_read


def test_retired_document_inventory_alias_cannot_load_the_source_catalog():
    from importlib.util import find_spec

    assert find_spec("company_wiki.document_understanding.decision_inventory") is None
    from company_wiki.source_catalog.narrative_decision_inventory import decision_versions

    assert "inventory" in decision_versions()


def test_processed_document_uses_source_contract_not_automation_dto():
    path = SOURCE_ROOT / "projection" / "processed_document.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    imports = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]

    assert "company_wiki.automation.narrative_contracts" not in imports
    assert "company_wiki.source_contract" in imports


def test_source_ref_wire_contract_round_trips_and_checks_content_identity():
    import pytest

    from company_wiki.source_contract.source_manifest import source_id_for_sha256
    from company_wiki.source_contract import SourceRef, SourceRefError

    digest = "a" * 64
    value = {
        "schema_version": "2.0",
        "document_id": "doc-example",
        "source_id": source_id_for_sha256(digest),
        "content_sha256": digest,
        "byte_size": 17,
        "mime_type": "text/plain",
    }

    assert SourceRef.from_dict(value).to_dict() == value
    with pytest.raises(SourceRefError, match="identity"):
        SourceRef.from_dict({**value, "source_id": "source:wrong"})
    with pytest.raises(SourceRefError, match="field set"):
        SourceRef.from_dict({**value, "physical_path": "C:/private/file.txt"})


def test_cross_layer_symbols_are_listed_in_their_owner_public_exports():
    expected_exports = {
        "source_contract/__init__.py": {
            "SourceReadError", "SourceRef", "SourceRefError", "SourceVersionPort",
            "plain_json_value",
        },
        "resource_budget.py": {
            "BudgetPolicy", "WorkBudget", "WorkBudgetExceeded", "load_budget_policy",
        },
        "document_model/native_table_rows.py": {"observes_pdf_table_row"},
        "document_model/pdf_table_observations.py": {"SCHEMA_OUT", "build_pdf_table_observations"},
        "document_model/reading_identity.py": {"native_table_rows_sha256", "pdf_table_observation_sha256"},
        "document_normalization/pdf_table_observations/__init__.py": {
            "build_pdf_table_observations",
        },
        "document_understanding/observation_adapter.py": {"wire_kind"},
        "document_understanding/summary_input.py": {
            "sent_policies", "unread_units", "SHARED_CONSTRAINTS",
        },
        "document_understanding/operating_states/assertion_roles.py": {
            "STATE_HEAD_PATTERN",
        },
        "source_catalog/narrative_decision_inventory.py": {"decision_versions"},
        "file_mutex.py": {
            "FileMutexLockedError", "os_file_mutex", "win32_filesystem_path",
        },
        "id_scope.py": {"normalize_id_scope"},
        "atomic_file.py": {"atomic_output", "atomic_replace"},
        "json_cli.py": {"JsonArgumentParser", "write_json_line"},
        "bounded_process.py": {"run_bounded", "run_json_process", "WINDOWS_WAIT_BOOTSTRAP"},
        "process_tree.py": {"WindowsJob", "assign_windows_job", "kill_owned_group"},
    }
    missing = []
    for relative, required in expected_exports.items():
        tree = ast.parse((SOURCE_ROOT / relative).read_text(encoding="utf-8-sig"))
        declared = set()
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(target, ast.Name) and target.id == "__all__"
                       for target in node.targets):
                continue
            if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                declared = {
                    item.value for item in node.value.elts
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                }
        absent = required - declared
        if absent:
            missing.append(f"{relative}: {sorted(absent)}")

    assert not missing, "cross-layer public exports are not declared:\n" + "\n".join(missing)


def test_package_public_exports_are_importable_attributes():
    import importlib

    package_names = (
        "source_catalog",
        "document_understanding",
        "document_normalization",
        "source_contract",
        "automation",
        "document_model",
        "narrative_artifact_contract",
        "narrative_subject",
        "parser_adapters",
    )
    missing = []
    for name in package_names:
        package = importlib.import_module(f"company_wiki.{name}")
        for export in getattr(package, "__all__", ()):
            if not hasattr(package, export):
                missing.append(f"{name}.{export}")

    assert not missing, "declared package exports are not available:\n" + "\n".join(missing)


def test_profile_registry_exposes_isolated_public_catalog_views():
    from company_wiki.document_understanding.profiles import registry

    first = registry.decision_inventory_inputs()
    original_id = first["families"][0]["id"]
    first["families"][0]["id"] = "caller-mutation"
    assert registry.decision_inventory_inputs()["families"][0]["id"] == original_id

    context = registry.context_policy_config()
    context["generic_navigation_titles"] = ["caller-mutation"]
    assert "caller-mutation" not in registry.context_policy_config().get(
        "generic_navigation_titles", ()
    )
    assert registry.normalize_form_type("20-F/A") == "20-f"

def test_app_loader_connects_only_literal_public_owner_ports():
    path = SOURCE_ROOT / "app" / "cli.py"
    tree = ast.parse(path.read_bytes())
    declared = {
        node.targets[0].id if isinstance(node, ast.Assign) else node.target.id: node.value.args[0].value
        for node in tree.body
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name) and node.value.func.id == "_Target"
    }
    targets = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Name) and node.func.id == "_Target"]
    assert declared and len(declared) == len(targets)
    for reference in declared.values():
        module, member = reference.split(":")
        package, owner_layer, *module_path = module.split(".")
        assert package == "company_wiki" and owner_layer in {"source_contract", "source_catalog", "automation"}
        assert module_path and member.isidentifier() and not member.startswith("_")
        owner_path = SOURCE_ROOT.joinpath(owner_layer, *module_path).with_suffix(".py")
        assert member in (_literal_exports(owner_path) or ()), reference
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            assert not any(isinstance(item, (ast.Import, ast.ImportFrom)) for item in ast.walk(node)), node.name

def test_feedback_ingress_and_local_action_worker_have_no_runtime_import_cycle():
    involved = {
        "tools.feedback_loop.intake",
        "tools.feedback_loop.local_host",
        "tools.feedback_loop.process_history",
    }
    loops = tuple(group for group in _BOUNDARIES.runtime_import_cycles() if involved.intersection(group))
    assert not loops


def test_normalization_and_replay_have_no_runtime_import_cycle():
    package = "company_wiki.document_normalization"
    cycles = tuple(
        group for group in _BOUNDARIES.runtime_import_cycles()
        if any(member == package or member.startswith(package + ".") for member in group)
    )
    assert not cycles, cycles


def test_model_protocols_and_neutral_document_values_have_no_runtime_cycles():
    owners = {
        "company_wiki.automation.narrative_model_runtime",
        "company_wiki.automation.narrative_model_scoped",
        "company_wiki.automation.narrative_model_extractive",
        "company_wiki.automation.narrative_summary_execution",
        "company_wiki.document_model",
    }
    loops = tuple(group for group in _BOUNDARIES.runtime_import_cycles() if owners.intersection(group))
    assert loops == ()


def test_assessment_and_bundle_codec_do_not_form_a_runtime_cycle():
    owners = {
        "company_wiki.source_catalog.narrative_contracts",
        "company_wiki.source_catalog.narrative_summary_assessment",
    }
    cycles = tuple(
        group for group in _BOUNDARIES.runtime_import_cycles() if owners.intersection(group)
    )
    assert cycles == ()


def test_structure_builder_and_layout_consumers_do_not_form_a_runtime_cycle():
    package = "company_wiki.document_understanding.structure"
    cycles = tuple(
        group for group in _BOUNDARIES.runtime_import_cycles()
        if any(member == package or member.startswith(package + ".") for member in group)
    )
    assert cycles == ()


def test_profile_probe_and_attachment_owners_do_not_form_a_runtime_cycle():
    package = "company_wiki.document_understanding.profiles"
    cycles = tuple(
        group for group in _BOUNDARIES.runtime_import_cycles()
        if any(member == package or member.startswith(package + ".") for member in group)
    )
    assert cycles == ()


def test_source_reading_decisions_and_native_geometry_do_not_form_runtime_cycles():
    owners = {
        "company_wiki.source_catalog." + name
        for name in (
            "narrative_decision_inventory", "narrative_evidence", "narrative_formats",
            "narrative_pdf_candidates", "narrative_pdf_intent", "narrative_pdf_reading",
            "narrative_reading", "narrative_selection", "narrative_selector_binding",
        )
    }
    assert not tuple(group for group in _BOUNDARIES.runtime_import_cycles() if owners.intersection(group))


def test_operating_reading_owners_do_not_form_a_runtime_cycle():
    package = "company_wiki.document_understanding.operating_states"
    cycles = tuple(
        group for group in _BOUNDARIES.runtime_import_cycles()
        if any(member == package or member.startswith(package + ".") for member in group)
    )
    assert cycles == ()


def test_production_runtime_imports_are_acyclic():
    assert _BOUNDARIES.runtime_import_cycles() == ()
