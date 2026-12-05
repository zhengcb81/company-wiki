"""CI and local-release contract checker for S6 Phase 3 (spec v2.0.0)."""
from __future__ import annotations

import configparser
from pathlib import Path
import re
import tomllib

SCHEMA = "s6-ci-contract/1"
_SYNTAX_ONLY_RUFF_RULES = frozenset({"E9", "F63", "F7", "F82"})
_DEFAULT_STALE_SHAS = (
    "82c74946",
    "1a62edf1d0",
)
_RUFF_SELECT_RE = re.compile(
    r"ruff\s+check\b[^\n]*?(?:--select(?:=|\s+)|-e\s+)[\"']?([A-Za-z0-9_,]+)",
    re.I,
)
_MYPY_BAD_FOLLOW_RE = re.compile(
    r"--follow-imports(?:=|\s+)[\"']?(skip|silent)\b",
    re.I,
)


def _normalize_command_text(text: str) -> str:
    """Flatten shell line-continuations and Python argv lists for token matching."""
    joined = re.sub(r"\\\r?\n\s*", " ", text)
    # Also flatten YAML multiline folded blocks and Python list strings lightly
    return joined


def _covers_target(command_text: str, target: str) -> bool:
    """Check whether a command line or script covers target or a parent directory of target."""
    normalized = target.strip().strip("/")
    if not normalized:
        return True
    parts = normalized.split("/")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    prefixes.append(".")
    for prefix in prefixes:
        escaped = re.escape(prefix)
        if re.search(rf"(?:^|[\s\"'\[,(=]){escaped}(?:$|[\s\"'\]),/])", command_text):
            return True
    return False


def _extract_matching_blocks(text: str, anchor: str) -> str:
    """Return lines/statements relevant to an anchor tool name."""
    normalized = _normalize_command_text(text)
    lines = normalized.splitlines()
    matched: list[str] = []
    for idx, line in enumerate(lines):
        if re.search(anchor, line, re.I):
            # Include nearby continuation lines in YAML run blocks / Python list calls
            end = min(len(lines), idx + 8)
            matched.append(" ".join(piece.strip() for piece in lines[idx:end]))
    return "\n".join(matched)


def _check_ruff(combined_text: str, root: Path, pyproject_rel: str) -> list[str]:
    errors: list[str] = []
    normalized = _normalize_command_text(combined_text)
    has_ruff = bool(
        re.search(r"\bruff\s+check\b", normalized)
        or re.search(r"[\"']ruff[\"']\s*,\s*[\"']check[\"']", normalized)
        or re.search(r"[\"']-m[\"']\s*,\s*[\"']ruff[\"']\s*,\s*[\"']check[\"']", normalized)
    )
    if not has_ruff:
        errors.append("CI-01:missing-full-ruff")
    else:
        for match in _RUFF_SELECT_RE.finditer(normalized):
            selected = [tok.strip().upper() for tok in match.group(1).split(",") if tok.strip()]
            if selected and (selected == ["E9"] or set(selected).issubset(_SYNTAX_ONLY_RUFF_RULES)):
                errors.append(f"CI-01:syntax-only-ruff-select:{match.group(1)}")
        if re.search(r"[\"']--select[\"']\s*,\s*[\"']E9(?:,[A-Za-z0-9_,]*)?[\"']", normalized):
            errors.append("CI-01:syntax-only-ruff-select:E9")

    # Check pyproject.toml / ruff.toml for syntax-only select
    for cfg_name in (pyproject_rel, "ruff.toml", ".ruff.toml"):
        if not cfg_name:
            continue
        cfg_path = (root / cfg_name).resolve()
        if not cfg_path.is_file() or not cfg_path.is_relative_to(root):
            continue
        try:
            with cfg_path.open("rb") as stream:
                data = tomllib.load(stream)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        ruff_cfg = data.get("tool", {}).get("ruff", {}) if cfg_name.endswith("pyproject.toml") else data
        if not isinstance(ruff_cfg, dict):
            continue
        for section in (ruff_cfg, ruff_cfg.get("lint", {})):
            if not isinstance(section, dict):
                continue
            select = section.get("select")
            if isinstance(select, list) and select:
                codes = {str(code).upper() for code in select}
                if codes.issubset(_SYNTAX_ONLY_RUFF_RULES):
                    errors.append(f"CI-01:syntax-only-ruff-config:{cfg_name}")
    return errors


def _check_compileall(combined_text: str, source_roots: list[str]) -> list[str]:
    errors: list[str] = []
    blocks = _extract_matching_blocks(combined_text, r"\bcompileall\b")
    if not blocks:
        return ["CI-02:missing-compileall"]
    if not re.search(r"(?:\s|^|[\"'])(?:-q|--quiet)(?:\s|$|[\"'],)", blocks):
        errors.append("CI-02:compileall-missing-quiet-flag")
    for src_root in source_roots:
        if not _covers_target(blocks, src_root):
            errors.append(f"CI-02:compileall-missing-root:{src_root}")
    return errors


def _check_mypy(combined_text: str, root: Path, mypy_targets: list[str], pyproject_rel: str) -> list[str]:
    errors: list[str] = []
    blocks = _extract_matching_blocks(combined_text, r"\bmypy\b")
    if not blocks:
        errors.append("CI-03:missing-mypy")
    else:
        for target in mypy_targets:
            if not _covers_target(blocks, target):
                errors.append(f"CI-03:mypy-missing-target:{target}")
        if _MYPY_BAD_FOLLOW_RE.search(blocks) or re.search(
            r"[\"']--follow-imports(?:=(?:skip|silent))?[\"'](?:\s*,\s*[\"'](?:skip|silent)[\"'])?",
            blocks,
        ):
            errors.append("CI-03:mypy-follow-imports-disabled:cli")

    # Inspect pyproject.toml [tool.mypy]
    if pyproject_rel:
        pyproj = (root / pyproject_rel).resolve()
        if pyproj.is_file() and pyproj.is_relative_to(root):
            try:
                with pyproj.open("rb") as stream:
                    data = tomllib.load(stream)
                mypy_cfg = data.get("tool", {}).get("mypy", {})
                if isinstance(mypy_cfg, dict):
                    fi = str(mypy_cfg.get("follow_imports", "")).strip().lower()
                    if fi in {"skip", "silent"}:
                        errors.append(f"CI-03:mypy-follow-imports-disabled:{pyproject_rel}:{fi}")
            except (OSError, tomllib.TOMLDecodeError):
                pass

    # Inspect mypy.ini / .mypy.ini / setup.cfg
    for ini_name in ("mypy.ini", ".mypy.ini", "setup.cfg"):
        ini_path = (root / ini_name).resolve()
        if not ini_path.is_file() or not ini_path.is_relative_to(root):
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(ini_path, encoding="utf-8-sig")
        except (OSError, configparser.Error):
            continue
        if parser.has_section("mypy"):
            fi = parser.get("mypy", "follow_imports", fallback="").strip().lower()
            if fi in {"skip", "silent"}:
                errors.append(f"CI-03:mypy-follow-imports-disabled:{ini_name}:{fi}")

    return errors


def _check_gate_scan(combined_text: str, required_zero_rules: list[str]) -> list[str]:
    errors: list[str] = []
    blocks = _extract_matching_blocks(combined_text, r"anti_trick_gate_spec[^\n]*\bscan\b")
    if not blocks:
        return ["CI-04:missing-gate-scan"]
    if "--strict" not in blocks:
        errors.append("CI-04:missing-flag:--strict")
    if "--no-slack" not in blocks:
        errors.append("CI-04:missing-flag:--no-slack")
    for rule in required_zero_rules:
        pattern = (
            rf"(?:--zero-rule(?:=|\s+)[\"']?{re.escape(rule)}\b"
            rf"|[\"']--zero-rule[\"']\s*,\s*[\"']{re.escape(rule)}[\"'])"
        )
        if not re.search(pattern, blocks):
            errors.append(f"CI-04:missing-zero-rule:{rule}")
    return errors


def _check_compliance_suites(
    root: Path,
    combined_text: str,
    *,
    require_redaction: bool,
    require_rollover: bool,
    redaction_suite_path: str | None,
    rollover_suite_path: str | None,
) -> list[str]:
    errors: list[str] = []

    def _verify_suite(
        *,
        explicit_rel: str | None,
        glob_pattern: str,
        required_symbol: str,
        missing_code: str,
        stub_code: str,
        excluded_code: str,
    ) -> None:
        if explicit_rel:
            candidate = (root / explicit_rel).resolve()
            matches = [candidate] if candidate.is_file() and candidate.is_relative_to(root) else []
        else:
            matches = [
                p for p in sorted(root.rglob(glob_pattern))
                if not any(part in {".git", ".venv", "__pycache__", "node_modules"} for part in p.parts)
            ]
        if not matches:
            errors.append(missing_code)
            return
        valid_binding = False
        for path in matches:
            try:
                content = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                continue
            if required_symbol in content:
                valid_binding = True
                rel = path.relative_to(root).as_posix()
                if re.search(rf"--ignore(?:=|\s+)[\"']?{re.escape(rel)}", combined_text):
                    errors.append(f"{excluded_code}:{rel}")
        if not valid_binding:
            errors.append(stub_code)

    if require_redaction:
        _verify_suite(
            explicit_rel=redaction_suite_path,
            glob_pattern="test_*redaction*compliance*.py",
            required_symbol="assert_redaction_compliance",
            missing_code="CI-05:missing-redaction-suite",
            stub_code="CI-05:redaction-suite-missing-binding",
            excluded_code="CI-05:redaction-suite-ignored",
        )
    if require_rollover:
        _verify_suite(
            explicit_rel=rollover_suite_path,
            glob_pattern="test_*rollover*durability*.py",
            required_symbol="assert_rollover_durability",
            missing_code="CI-05:missing-rollover-suite",
            stub_code="CI-05:rollover-suite-missing-binding",
            excluded_code="CI-05:rollover-suite-ignored",
        )
    return errors


def _check_pytest_coverage(
    combined_text: str,
    *,
    has_workflows: bool,
    require_dual_platform: bool,
    required_platforms: list[str],
) -> list[str]:
    errors: list[str] = []
    normalized = _normalize_command_text(combined_text)
    if "pytest_probe" not in normalized:
        errors.append("CI-06:missing-pytest-probe")

    cov_blocks = _extract_matching_blocks(combined_text, r"anti_trick_gate_spec[^\n]*\bcoverage\b")
    if not cov_blocks:
        errors.append("CI-06:missing-coverage-command")
    elif "--repo-root" not in cov_blocks:
        errors.append("CI-06:missing-coverage-repo-root")

    if require_dual_platform:
        if has_workflows:
            platform_runners = {
                "linux": ("ubuntu-latest", "ubuntu-"),
                "windows": ("windows-latest", "windows-"),
            }
            for plat in required_platforms:
                runners = platform_runners.get(plat, (plat,))
                if not any(runner in normalized for runner in runners):
                    errors.append(f"CI-06:missing-runner-platform:{plat}")
                if cov_blocks and not re.search(
                    rf"(?:--platform(?:=|\s+)[\"']?{re.escape(plat)}\b|[\"']--platform[\"']\s*,\s*[\"']{re.escape(plat)}[\"'])",
                    cov_blocks,
                ):
                    errors.append(f"CI-06:missing-coverage-platform:{plat}")
        else:
            # No-remote repo: verify local release entry explicitly verifies both platforms
            if "--verify-both" not in normalized and not (
                "linux" in normalized and "windows" in normalized
            ):
                errors.append("CI-06:missing-local-dual-platform-verification")
    return errors


def _check_stale_shas(file_texts: dict[str, str], stale_shas: set[str]) -> list[str]:
    errors: list[str] = []
    for rel, text in sorted(file_texts.items()):
        lower = text.lower()
        for sha in sorted(stale_shas):
            needle = sha.strip().lower()
            if needle and needle in lower:
                errors.append(f"CI-07:stale-pinned-sha:{rel}:{needle}")
    return errors


def check_ci_contract(root: Path, config: dict) -> dict:
    """Validate a repository's CI workflows or local release entry against S6 P3 contract."""
    if not isinstance(config, dict) or config.get("schema") != SCHEMA:
        raise ValueError(f"ci-contract config requires schema {SCHEMA!r}")

    repo_root = Path(root).resolve(strict=True)
    workflow_files_cfg = config.get("workflow_files")
    local_entries_cfg = config.get("local_release_entries", [])
    if not isinstance(local_entries_cfg, list) or not all(isinstance(p, str) for p in local_entries_cfg):
        raise ValueError("local_release_entries must be an array of repository-relative paths")

    workflow_paths: list[Path] = []
    if workflow_files_cfg is None:
        wf_dir = repo_root / ".github" / "workflows"
        if wf_dir.is_dir():
            workflow_paths = sorted([*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml")])
    else:
        if not isinstance(workflow_files_cfg, list) or not all(isinstance(p, str) for p in workflow_files_cfg):
            raise ValueError("workflow_files must be an array of repository-relative paths")
        for rel in workflow_files_cfg:
            candidate = (repo_root / rel).resolve()
            if not candidate.is_relative_to(repo_root) or not candidate.is_file():
                raise ValueError(f"configured workflow file missing: {rel}")
            workflow_paths.append(candidate)

    local_paths: list[Path] = []
    for rel in local_entries_cfg:
        candidate = (repo_root / rel).resolve()
        if not candidate.is_relative_to(repo_root) or not candidate.is_file():
            raise ValueError(f"configured local release entry missing: {rel}")
        local_paths.append(candidate)

    inspected_paths = [*workflow_paths, *local_paths]
    if not inspected_paths:
        return {
            "schema": SCHEMA,
            "valid": False,
            "checked_files": [],
            "errors": ["CI-00:no-ci-workflow-or-local-release-entry"],
        }

    file_texts: dict[str, str] = {}
    for path in inspected_paths:
        rel = path.relative_to(repo_root).as_posix()
        file_texts[rel] = path.read_text(encoding="utf-8-sig")

    combined_text = "\n\n".join(file_texts.values())

    source_roots = config.get("source_roots", [])
    if not isinstance(source_roots, list) or not all(isinstance(item, str) for item in source_roots):
        raise ValueError("source_roots must be an array of paths")
    mypy_targets = config.get("mypy_targets", source_roots)
    if not isinstance(mypy_targets, list) or not all(isinstance(item, str) for item in mypy_targets):
        raise ValueError("mypy_targets must be an array of paths")

    pyproject_rel = str(config.get("pyproject", "pyproject.toml"))
    required_zero_rules = config.get("required_zero_rules", ["AT-11", "AT-13", "AT-14"])
    if not isinstance(required_zero_rules, list) or not all(isinstance(r, str) for r in required_zero_rules):
        raise ValueError("required_zero_rules must be an array of rule names")

    require_dual = bool(config.get("require_dual_platform", True))
    required_platforms = config.get("required_platforms", ["linux", "windows"])
    if not isinstance(required_platforms, list) or not all(isinstance(p, str) for p in required_platforms):
        raise ValueError("required_platforms must be an array of platform names")

    require_redaction = bool(config.get("require_redaction_suite", True))
    require_rollover = bool(config.get("require_rollover_suite", True))
    redaction_suite_path = config.get("redaction_suite_path")
    rollover_suite_path = config.get("rollover_suite_path")

    extra_stale = config.get("stale_pinned_shas", [])
    if not isinstance(extra_stale, list) or not all(isinstance(s, str) for s in extra_stale):
        raise ValueError("stale_pinned_shas must be an array of SHA prefixes")
    stale_shas = set(_DEFAULT_STALE_SHAS) | {s.strip() for s in extra_stale if s.strip()}

    errors: list[str] = []
    errors.extend(_check_ruff(combined_text, repo_root, pyproject_rel))
    errors.extend(_check_compileall(combined_text, source_roots))
    errors.extend(_check_mypy(combined_text, repo_root, mypy_targets, pyproject_rel))
    errors.extend(_check_gate_scan(combined_text, required_zero_rules))
    errors.extend(
        _check_compliance_suites(
            repo_root,
            combined_text,
            require_redaction=require_redaction,
            require_rollover=require_rollover,
            redaction_suite_path=redaction_suite_path,
            rollover_suite_path=rollover_suite_path,
        )
    )
    errors.extend(
        _check_pytest_coverage(
            combined_text,
            has_workflows=bool(workflow_paths),
            require_dual_platform=require_dual,
            required_platforms=required_platforms,
        )
    )
    errors.extend(_check_stale_shas(file_texts, stale_shas))

    return {
        "schema": SCHEMA,
        "valid": not errors,
        "checked_files": sorted(file_texts.keys()),
        "errors": errors,
    }
