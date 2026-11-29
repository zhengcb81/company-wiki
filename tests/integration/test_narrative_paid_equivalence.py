"""Offline demonstration of equivalent paid work after a real code fingerprint change."""

from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

import pytest

from company_wiki.automation.migrations import inspect_schema
from company_wiki.automation.models import canonical_json, canonical_json_hash
from company_wiki.automation.narrative_generation_binding import generation_sha256
from company_wiki.automation.narrative_run_store import NarrativeRunStore
from company_wiki.source_catalog.narrative_artifact_store import NarrativeArtifactDraft
from integration import test_narrative_generation_reuse as fixture
from support.narrative_batch_fixtures import freeze_historical_auto


loopback_model_server = fixture.loopback_model_server


def bootstrap(root, label, module, *, change, change_wire=False):
    """Install an isolated comment-only Python module and observe only digests."""
    launch = root / ("launch-" + label)
    launch.mkdir()
    source = module.read_bytes()
    physical = module
    if change:
        physical = launch / module.name
        change_source = b"\n# Numerical and citation behavior is unchanged.\n"
        if change_wire:
            change_source = b"""
from dataclasses import replace
_original_build_model_request = build_model_request

def build_model_request(*args, **kwargs):
    request = _original_build_model_request(*args, **kwargs)
    return replace(request, instruction=request.instruction + " Include scope distinctions.")
"""
        physical.write_bytes(source + change_source)
    observations = root / (label + "-request-hashes.jsonl")
    loaded = root / (label + "-loaded-sha.json")
    code = r"""
from functools import wraps
from hashlib import sha256
import json
from pathlib import Path
import sys
import company_wiki.automation as package
from company_wiki.implementation_identity import code_sha256

physical = Path(PHYSICAL)
observations = Path(OBSERVATIONS)
loaded = Path(LOADED)
if ALTERED:
    assert 'company_wiki.automation.narrative_model_runtime' not in sys.modules
    package.__path__.insert(0, str(physical.parent))
from company_wiki.automation import narrative_model_runtime as runtime
assert Path(runtime.__file__).resolve() == physical.resolve()
runtime_digest = code_sha256(physical, universal_newlines=True)
loaded.write_text(json.dumps({'runtime_sha256': runtime_digest}), encoding='utf-8')
from company_wiki.automation.narrative_model_caller import BudgetedNarrativeCaller

original = BudgetedNarrativeCaller.generate

@wraps(original)
def observe(self, context, request, **kwargs):
    value = {
        'runtime_sha256': runtime_digest,
        'model_input_sha256': request.input_sha256,
        'http_body_sha256': sha256(self._model.request_bytes(request)).hexdigest(),
        'attempt_id': context.attempt.attempt_id,
    }
    with observations.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(value) + '\n')
    return original(self, context, request, **kwargs)

BudgetedNarrativeCaller.generate = observe
"""
    for key, value in (("PHYSICAL", str(physical)), ("OBSERVATIONS", str(observations)),
                       ("LOADED", str(loaded)), ("ALTERED", change)):
        code = code.replace(key, repr(value))
    (launch / "sitecustomize.py").write_text(code, encoding="utf-8")
    return launch, observations, loaded


def binding_hash(row):
    return canonical_json_hash({
        "schema_version": "narrative-model-attempt/2",
        "model_input_sha256": row["model_input_sha256"],
        "http_body_sha256": row["http_body_sha256"],
    })


def _publish_more_recent_other_requests(catalog, original_pin):
    artifacts = catalog.open_narrative_artifact_store()
    original, content = artifacts.read_exact(
        artifact_version_id=original_pin["artifact_version_id"],
        document_id=original_pin["document_id"],
        source_id=original_pin["source_id"],
        source_sha256=original_pin["source_sha256"],
    )
    original_activation = datetime.fromisoformat(original.activated_at)
    metadata = json.loads(original.metadata_json)
    for index in range(1, 33):
        effect_id = f"fixture-other-wire-{index}"
        metadata["paid_model_reuse"].update(
            effect_id=effect_id, request_sha256=sha256(effect_id.encode()).hexdigest(),
        )
        activation = (original_activation + timedelta(seconds=index)).isoformat().replace("+00:00", "Z")
        draft = NarrativeArtifactDraft(
            effect_id=effect_id, work_key=sha256(f"work/{effect_id}".encode()).hexdigest(),
            document_id=original.document_id, source_id=original.source_id,
            source_sha256=original.source_sha256, producer_name=original.producer_name,
            producer_version=original.producer_version, policy_sha256=original.policy_sha256,
            selection_status=original.selection_status, quality_status=original.quality_status,
            metadata_json=json.dumps(metadata), created_at=activation,
        )
        prepared = artifacts.prepare(draft, content)
        artifacts.activate(effect_id, verified_after_hash=prepared.content_sha256, activated_at=activation)


def test_model_implementation_comment_must_keep_one_paid_wire(loopback_model_server, monkeypatch, record_property):
    monkeypatch.setenv("DEEPSEEK_API_KEY", fixture.official.batch_fixtures.KEY)
    runtime = Path(fixture.__file__).resolve().parents[2] / "src/company_wiki/automation/narrative_model_runtime.py"
    with fixture.setup_source(loopback_model_server.endpoint, "application/pdf") as (
        root, catalog, config, llm, imported, kind,
    ):
        old = "implementation-a"
        new = "implementation-b"
        old_launch, old_marks, old_loaded = bootstrap(root, "before", runtime, change=False)
        new_launch, new_marks, new_loaded = bootstrap(root, "after", runtime, change=True)
        old_db, new_db = root / "origin.sqlite", root / "new.sqlite"
        first = fixture.request_path(root, imported, loopback_model_server.endpoint, old, selector_version="0.9.0")
        child, first_result = fixture.invoke(root, config, first, llm, old, database=old_db, bootstrap=old_launch)
        assert (child.returncode, first_result["status"]) == (0, "completed")
        origin = NarrativeRunStore(old_db)
        doc = imported["source_ref"]["document_id"]
        old_generation = origin.final_generations(old)[doc]
        original_run = origin.get_run(old)
        assert original_run is not None
        assert origin.bound_item_generation(original_run, "another-source") is None
        assert origin.bound_item_generation(original_run, doc) is not None
        [old_charge] = origin.reservations_for_run(old)
        old_charge_before = asdict(old_charge)
        assert old_charge.usage_status == "known"
        [old_observation] = [json.loads(line) for line in old_marks.read_text(encoding="utf-8").splitlines()]
        assert old_charge.attempt_id == old_observation["attempt_id"]
        assert old_charge.request_sha256 == binding_hash(old_observation)
        assert old_observation["http_body_sha256"] == sha256(loopback_model_server.requests[0][1]).hexdigest()
        assert len(loopback_model_server.requests) == 1 and not loopback_model_server.errors

        _publish_more_recent_other_requests(catalog, first_result["documents"][0]["artifact_ref"])
        second = fixture.request_path(root, imported, loopback_model_server.endpoint, new, selector_version="0.9.0")
        child, second_result = fixture.invoke(root, config, second, llm, new, database=new_db, bootstrap=new_launch)
        assert (child.returncode, second_result["status"]) == (0, "completed")
        assert not loopback_model_server.errors
        old_sha = json.loads(old_loaded.read_text(encoding="utf-8"))["runtime_sha256"]
        new_sha = json.loads(new_loaded.read_text(encoding="utf-8"))["runtime_sha256"]
        assert old_sha == old_observation["runtime_sha256"] and new_sha != old_sha
        assert [asdict(row) for row in origin.reservations_for_run(old)] == [old_charge_before]
        assert origin.final_generations(old)[doc] == old_generation
        newer_store = NarrativeRunStore(new_db)
        recent_charges = newer_store.reservations_for_run(new)
        assert old_generation["reading_model_boundary"]["implementation_dependencies"]["runtime"] == old_sha
        before_ref = first_result["documents"][0]["artifact_ref"]
        after_ref = second_result["documents"][0]["artifact_ref"]
        assert fixture.public_read(root, config, imported, kind, exact=fixture.exact_ref(imported, before_ref))[2]["replay_status"] == "verified"
        evidence = {
            "origin_runtime_sha256": old_sha,
            "candidate_runtime_sha256": new_sha,
            "origin_generation_sha256": canonical_json_hash(old_generation),
            "origin_model_input_sha256": old_observation["model_input_sha256"],
            "origin_http_body_sha256": old_observation["http_body_sha256"],
            "origin_request_sha256": old_charge.request_sha256,
            "actual_http_posts": len(loopback_model_server.requests),
            "origin_reservations": 1,
            "candidate_reservations": len(recent_charges),
            "candidate_artifact_is_original": before_ref == after_ref,
        }
        if len(loopback_model_server.requests) == 2:
            [second_observation] = [json.loads(line) for line in new_marks.read_text(encoding="utf-8").splitlines()]
            [new_charge] = recent_charges
            new_generation = newer_store.final_generations(new)[doc]
            assert new_generation["reading_model_boundary"]["implementation_dependencies"]["runtime"] == new_sha
            assert canonical_json_hash(old_generation) != canonical_json_hash(new_generation)
            assert new_generation["selection_generation"]["material_sha256"] == old_generation["selection_generation"]["material_sha256"]
            assert second_observation["runtime_sha256"] == new_sha
            assert second_observation["http_body_sha256"] == sha256(loopback_model_server.requests[1][1]).hexdigest()
            assert second_observation["http_body_sha256"] == old_observation["http_body_sha256"]
            assert second_observation["model_input_sha256"] == old_observation["model_input_sha256"]
            assert new_charge.attempt_id == second_observation["attempt_id"]
            assert binding_hash(second_observation) == new_charge.request_sha256 == old_charge.request_sha256
            evidence.update(candidate_generation_sha256=canonical_json_hash(new_generation),
                            candidate_model_input_sha256=second_observation["model_input_sha256"],
                            candidate_http_body_sha256=second_observation["http_body_sha256"],
                            candidate_request_sha256=new_charge.request_sha256,
                            identical_material_sha256=new_generation["selection_generation"]["material_sha256"])
        record_property("request_equivalence_evidence", json.dumps(evidence, sort_keys=True))
        assert evidence["actual_http_posts"] == 1, evidence
        assert not recent_charges and after_ref == before_ref
        assert not new_marks.exists()

        child, replay = fixture.invoke(root, config, second, llm, new, database=new_db, bootstrap=new_launch)
        assert child.returncode == 0
        assert replay["documents"] == second_result["documents"]
        assert replay["budget"] == second_result["budget"]
        assert len(loopback_model_server.requests) == 1 and not new_marks.exists()

        changed = "different-wire"
        changed_launch, changed_marks, _ = bootstrap(root, changed, runtime, change=True, change_wire=True)
        changed_db = root / "changed.sqlite"
        changed_request = fixture.request_path(
            root, imported, loopback_model_server.endpoint, changed, selector_version="0.9.0",
        )
        child, changed_result = fixture.invoke(
            root, config, changed_request, llm, changed, database=changed_db, bootstrap=changed_launch,
        )
        assert (child.returncode, changed_result["status"]) == (0, "completed")
        assert len(loopback_model_server.requests) == 2
        [different] = [json.loads(line) for line in changed_marks.read_text(encoding="utf-8").splitlines()]
        assert different["model_input_sha256"] == old_observation["model_input_sha256"]
        assert different["http_body_sha256"] != old_observation["http_body_sha256"]
        assert different["http_body_sha256"] == sha256(loopback_model_server.requests[1][1]).hexdigest()
        [new_charge] = NarrativeRunStore(changed_db).reservations_for_run(changed)
        assert new_charge.request_sha256 == binding_hash(different) != old_charge.request_sha256
        assert changed_result["documents"][0]["artifact_ref"] != before_ref
        assert [asdict(row) for row in origin.reservations_for_run(old)] == [old_charge_before]


@pytest.mark.parametrize("case", ("known-auto", "unlocated-auto", "changed-wire", 5, 6, 7))
def test_legacy_completed_output_reuses_only_proven_local_auto(
    loopback_model_server, monkeypatch, case,
):
    monkeypatch.setenv("DEEPSEEK_API_KEY", fixture.official.batch_fixtures.KEY)
    runtime = Path(fixture.__file__).resolve().parents[2] / "src/company_wiki/automation/narrative_model_runtime.py"
    with fixture.setup_source(loopback_model_server.endpoint, "application/pdf") as (
        root, catalog, config, llm, imported, kind,
    ):
        original, candidate = "legacy-completed", "current-implementation"
        old_launch, _, _ = bootstrap(root, "legacy", runtime, change=False)
        bootstrap_code = old_launch / "sitecustomize.py"
        with bootstrap_code.open("a", encoding="utf-8") as stream:
            stream.write(
                "\nfrom company_wiki.automation.narrative_projection import NarrativeEffectDispatcher\n"
                "# Pre-upgrade publication bytes had no paid-origin metadata.\n"
                "NarrativeEffectDispatcher._paid_reuse_proof = lambda *args: None\n"
            )
        new_launch, marks, _ = bootstrap(
            root, "current", runtime, change=True, change_wire=case == "changed-wire",
        )
        original_db = root / "original.sqlite"
        historical = isinstance(case, int)
        current_db = root / "current.sqlite" if historical or case == "unlocated-auto" else original_db
        first = fixture.request_path(root, imported, loopback_model_server.endpoint, original, selector_version="0.9.0")
        child, first_result = fixture.invoke(root, config, first, llm, original,
                                             database=original_db, bootstrap=old_launch)
        assert (child.returncode, first_result["status"]) == (0, "completed")
        original_pin = first_result["documents"][0]["artifact_ref"]
        with closing(catalog.open_narrative_artifact_reader()) as reader:
            published, _ = reader.read_exact(
                artifact_version_id=original_pin["artifact_version_id"], document_id=original_pin["document_id"],
                source_id=original_pin["source_id"], source_sha256=original_pin["source_sha256"],
            )
        assert "paid_model_reuse" not in json.loads(published.metadata_json)
        assert not list(catalog.legacy_narrative_generation_directory().glob("*.json"))
        original_store = NarrativeRunStore(original_db)
        prior_charges = original_store.reservations_for_run(original)
        assert len(prior_charges) == len(loopback_model_server.requests) == 1
        if historical:
            item_key = imported["source_ref"]["document_id"]
            base = original_store.bound_item_generation(original_store.get_run(original), item_key)
            pointer_json = canonical_json({"schema_version": "narrative-generation-recovery/1",
                                           "automation_db": str(original_db), "run_id": original})
            pointer = catalog.legacy_narrative_generation_directory() / (generation_sha256(base) + ".json")
            pointer.write_text(pointer_json, encoding="utf-8")
            original_structure, original_bytes = freeze_historical_auto(original_db, case)

        second = fixture.request_path(root, imported, loopback_model_server.endpoint, candidate, selector_version="0.9.0")
        child, second_result = fixture.invoke(root, config, second, llm, candidate,
                                              database=current_db, bootstrap=new_launch)
        assert (child.returncode, second_result["status"]) == (0, "completed")
        assert not loopback_model_server.errors
        candidate_charges = NarrativeRunStore(current_db).reservations_for_run(candidate)
        if historical:
            assert original_db.read_bytes() == original_bytes
            assert inspect_schema(original_db) == original_structure
            assert pointer.read_text(encoding="utf-8") == pointer_json
        else:
            assert NarrativeRunStore(original_db).reservations_for_run(original) == prior_charges
        if case in {"unlocated-auto", "changed-wire"}:
            assert len(loopback_model_server.requests) == 2
            [new_charge] = candidate_charges
            [actual] = [json.loads(line) for line in marks.read_text(encoding="utf-8").splitlines()]
            assert new_charge.request_sha256 == binding_hash(actual)
            assert (new_charge.request_sha256 != prior_charges[0].request_sha256) == (case == "changed-wire")
            assert second_result["documents"][0]["artifact_ref"] != original_pin
        else:
            assert len(loopback_model_server.requests) == 1
            assert not candidate_charges
            assert second_result["documents"][0]["artifact_ref"] == original_pin
            if historical:
                _, _, cold_read = fixture.public_read(
                    root, config, imported, kind, exact=fixture.exact_ref(imported, original_pin),
                )
                assert cold_read["replay_status"] == "verified"
