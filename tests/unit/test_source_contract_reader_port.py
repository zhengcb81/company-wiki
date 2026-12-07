"""Source contracts accept a narrow backend, without importing a catalog."""
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from company_wiki.source_catalog.source_reader import SourceVersionReader
from company_wiki.source_contract import (
    SourceExportBundleV2,
    SourceExportError,
    SourceExportPort,
    SourceVersionPort,
)
from contract.test_source_export_v2 import _fixture
from contract.test_source_read_policy import _runtime_snapshot


def test_source_reader_hides_owner_state_and_internal_operations(tmp_path):
    catalog, _, _, ref, _ = _fixture(tmp_path, text_mode=True)
    try:
        reader = SourceVersionReader(catalog)
        for name in (
            "catalog", "_catalog", "_runtime_policy", "_read_context",
            "_candidate_pages", "_describe_version", "_verified_version", "_verified_location",
        ):
            with pytest.raises(AttributeError):
                getattr(reader, name)
        with pytest.raises(AttributeError):
            setattr(reader, "catalog", catalog)
        assert reader.verify_version(ref, purpose="source_export").content_sha256 == ref.content_sha256
    finally:
        catalog.close()


def test_version_port_carries_pathless_reads_without_catalog_owner_operations(tmp_path):
    catalog, _, _, ref, _ = _fixture(tmp_path, text_mode=True)
    try:
        reader = SourceVersionReader(catalog)
        port = reader.as_version_port()
        assert isinstance(port, SourceVersionPort)
        for name in (
            "catalog", "_reader", "_verified_location", "query_local", "query_exact_pair_ref",
            "verify_reusable_version", "open_described_version",
        ):
            with pytest.raises(AttributeError):
                getattr(port, name)
        assert port.open_version(ref, purpose="preview").data == reader.open_version(
            ref, purpose="preview",
        ).data
        assert port.describe_version(ref) == reader.describe_version(ref)
    finally:
        catalog.close()


def test_export_port_only_exposes_export_operations(tmp_path):
    catalog, _, _, ref, span = _fixture(tmp_path, text_mode=True)
    try:
        port = SourceVersionReader(catalog).as_export_port()
        assert isinstance(port, SourceExportPort)
        for name in ("catalog", "stream_version", "describe_processing_version", "_reader"):
            with pytest.raises(AttributeError):
                getattr(port, name)
        assert SourceExportBundleV2.build(source_reader=port, refs=(ref,), evidence_spans=(span,))
    finally:
        catalog.close()


def test_source_reader_owns_its_explicit_compatibility_snapshot(tmp_path):
    catalog, _, _, _, _ = _fixture(tmp_path, text_mode=True)
    try:
        policy = _runtime_snapshot(catalog.config)
        reader = SourceVersionReader(catalog, runtime_policy=policy)
        original = reader.read_policy_sha256()
        policy["flags"]["legacy_bridge_enabled"] = True
        assert reader.read_policy_sha256() == original
    finally:
        catalog.close()


def test_export_accepts_delegating_read_backend_without_concrete_inheritance(tmp_path):
    catalog, _, _, ref, span = _fixture(tmp_path, text_mode=True)
    reader = SourceVersionReader(catalog)

    class Backend:
        open_version = reader.open_version
        verify_version = reader.verify_version
        describe_version = reader.describe_version

    try:
        assert SourceExportBundleV2.build(source_reader=Backend(), refs=(ref,),
                                         evidence_spans=(span,)).bundle_sha256
    finally:
        catalog.close()


def _pure_identity_contract_probe(*, additional_import=""):
    source_root = Path(__file__).resolve().parents[2] / "src"
    code = '''
import importlib.abc
from pathlib import Path
import sys

class NoCatalogRuntime(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'company_wiki.source_catalog' or fullname.startswith('company_wiki.source_catalog.'):
            raise AssertionError('pure source contract imported catalog runtime: ' + fullname)

source_root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(source_root))
sys.meta_path.insert(0, NoCatalogRuntime())
from company_wiki.source_contract import source_version
from company_wiki.source_contract.source_version import SourceRef, VerifiedContent
assert Path(source_version.__file__).resolve() == source_root / 'company_wiki/source_contract/source_version.py'
assert not any(m.startswith('company_wiki.source_catalog') for m in sys.modules)
assert SourceRef and VerifiedContent
'''
    # pytest's conftest changes only this process's sys.path. The fresh probe
    # must bind the candidate tree rather than rely on PYTHONPATH or an older
    # editable install; -S also prevents unrelated site startup dependencies.
    return subprocess.run(
        [sys.executable, '-I', '-S', '-B', '-c', code + additional_import, str(source_root)],
        capture_output=True, text=True, timeout=10,
    )


@pytest.mark.parametrize("inherited_pythonpath", ["absent", "unrelated-tree"])
def test_pure_source_identity_contract_import_has_no_catalog_runtime(
    tmp_path, monkeypatch, inherited_pythonpath,
):
    if inherited_pythonpath == "absent":
        monkeypatch.delenv("PYTHONPATH", raising=False)
    else:
        shadow = tmp_path / "company_wiki"
        shadow.mkdir()
        (shadow / "__init__.py").write_text("raise AssertionError('wrong source tree')\n")
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    result = _pure_identity_contract_probe()
    assert result.returncode == 0, result.stderr


def test_pure_source_identity_import_probe_rejects_catalog_dependency():
    result = _pure_identity_contract_probe(additional_import="\nimport company_wiki.source_catalog\n")
    assert result.returncode != 0
    assert "pure source contract imported catalog runtime: company_wiki.source_catalog" in result.stderr


# ---------------------------------------------------------------------------
# B-01: the three source-side layers stay free of the catalog runtime.
#
# The probe is a fresh ``-I -B`` interpreter with a ``MetaPathFinder`` that
# refuses the storage layer, the catalog, the automation layer, the app layer
# and ``sqlite3`` itself.  Each layer is imported on its own, so a layer that
# reached sideways into another layer would fail the import rather than pass
# quietly.
# ---------------------------------------------------------------------------

#: Modules every source-side layer must never reach.
_B01_BLOCKED_ROOTS = (
    "sqlite3",
    "company_wiki.catalog_storage",
    "company_wiki.source_catalog",
    "company_wiki.automation",
    "company_wiki.app",
)

#: The layer under test and the layers it must not pull in.
_B01_LAYER_CASES = (
    (
        "company_wiki.source_contract",
        (
            "company_wiki.document_model",
            "company_wiki.document_understanding",
        ),
    ),
    (
        "company_wiki.document_model",
        ("company_wiki.document_understanding",),
    ),
    (
        "company_wiki.document_understanding",
        (),
    ),
)


def _pure_layer_probe(*, target: str, forbidden: tuple[str, ...], extra_import: str = ""):
    """Import one layer in a fresh interpreter that refuses ``forbidden``."""
    source_root = Path(__file__).resolve().parents[2] / "src"
    code = f'''
import importlib.abc
from pathlib import Path
import sys

FORBIDDEN = {list(forbidden)!r}

class NoForbiddenRuntime(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        for name in FORBIDDEN:
            if fullname == name or fullname.startswith(name + "."):
                raise AssertionError("pure layer imported forbidden runtime: " + fullname)
        return None

source_root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(source_root))
sys.meta_path.insert(0, NoForbiddenRuntime())
{extra_import}
import {target}
loaded = [name for name in sys.modules
          if any(name == blocked or name.startswith(blocked + ".") for blocked in FORBIDDEN)]
assert not loaded, loaded
module_file = Path(sys.modules[{target!r}].__file__).resolve()
assert module_file.is_relative_to(source_root), module_file
'''
    # ``-I`` keeps an inherited PYTHONPATH and an installed copy of this
    # package out of the probe; the candidate tree is bound explicitly above.
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, str(source_root)],
        capture_output=True, text=True, timeout=60,
    )


@pytest.mark.parametrize("target,layer_blocklist", _B01_LAYER_CASES)
def test_source_side_layers_import_without_the_catalog_runtime(target, layer_blocklist):
    """``source_contract``, ``document_model`` and ``document_understanding`` are pure."""
    forbidden = tuple(dict.fromkeys(_B01_BLOCKED_ROOTS + layer_blocklist))
    result = _pure_layer_probe(target=target, forbidden=forbidden)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("target,layer_blocklist", _B01_LAYER_CASES)
def test_purity_probe_really_blocks_the_catalog_runtime(target, layer_blocklist):
    """The refusal is real: the same probe fails when the blocked layer is imported."""
    forbidden = tuple(dict.fromkeys(_B01_BLOCKED_ROOTS + layer_blocklist))
    result = _pure_layer_probe(
        target=target,
        forbidden=forbidden,
        extra_import="\nimport company_wiki.source_catalog\n",
    )
    assert result.returncode != 0
    assert "pure layer imported forbidden runtime: company_wiki.source_catalog" in result.stderr


def test_public_backend_cannot_attest_forged_bytes_using_correct_identity_fields(tmp_path):
    catalog, _, _, ref, span = _fixture(tmp_path, text_mode=True)
    reader = SourceVersionReader(catalog)

    class Backend:
        verify_version = reader.verify_version
        describe_version = reader.describe_version

        def open_version(self, ref, *, purpose):
            original = reader.open_version(ref, purpose=purpose)
            # The actual selected quote stays untouched. The altered prefix
            # must still invalidate the whole original.
            assert span.coordinates.char_start > 0 and original.data[0] != 0
            return replace(original, data=b"\x00" + original.data[1:])

    try:
        with pytest.raises(SourceExportError, match='source bytes do not match'):
            SourceExportBundleV2.build(source_reader=Backend(), refs=(ref,), evidence_spans=(span,))
    finally:
        catalog.close()


def test_stream_observation_uses_its_digest_even_if_a_subclass_overrides_reporting():
    from company_wiki.source_contract.source_version import (
        SourceByteVerifier, SourceRef, SourceRefMismatchError, VerifiedContent,
    )

    original = b"real source"
    digest = sha256(original).hexdigest()
    ref = SourceRef("fixture-document", "urn:company-wiki:source:sha256:" + digest,
                    digest, len(original), "text/plain")

    class ReportingOverride(SourceByteVerifier):
        def hexdigest(self):
            return digest

    verifier = ReportingOverride(retain_bytes=True)
    verifier.update(b"fake source")
    with pytest.raises(SourceRefMismatchError, match="source bytes do not match"):
        VerifiedContent.from_observation(
            ref, verifier.observe(), read_at="2026-11-09T00:00:00Z",
            policy_sha256="a" * 64, source_read_policy_sha256="b" * 64,
        )
