#!/usr/bin/env python3
# /// script
# requires-python = ">=3.8"
# ///
"""
Validate a skill folder against the open SKILL.md format.

Usage:
    python3 scripts/validate.py <path-to-skill-folder>
    python3 scripts/validate.py <path-to-skill-folder> --format json
    python3 scripts/validate.py <path-to-skill-folder> --json-out /tmp/skill-report.json
    python3 scripts/validate.py --self-test
    python3 scripts/validate.py --help

Exit codes:
    0 = pass (warnings allowed)
    1 = fail (at least one error)
    2 = usage error (bad arguments, missing path)

Errors include format and mechanism failures. Warnings include incomplete coverage.
Only run on trusted scripts: scratch copying is not an OS sandbox.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import stat
import sys
import tempfile
from typing import Any


# Errors are spec violations; warnings are quality nudges.
SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"

# name: lowercase letters, digits, hyphens. 1-64 chars.
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_MAX = 64
DESCRIPTION_MAX = 1024
COMPATIBILITY_MAX = 500
BODY_MAX_LINES = 500


class FrontmatterParseError(ValueError):
    """Raised when frontmatter parsing fails."""


# ---------------------------------------------------------------------------
# Frontmatter parsing (stdlib only)
# ---------------------------------------------------------------------------


def _parse_scalar(raw: str) -> Any:
    value = raw.strip()
    if value == "":
        return ""
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "none", "~"}:
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _collect_block_scalar(
    lines: list[str], start_idx: int, min_indent: int, folded: bool
) -> tuple[str, int]:
    block_lines: list[str] = []
    i = start_idx
    while i < len(lines):
        line = lines[i]
        if line.strip() == "":
            block_lines.append("")
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent < min_indent:
            break
        block_lines.append(line[min_indent:])
        i += 1

    if not folded:
        return ("\n".join(block_lines)).rstrip(), i

    paragraphs: list[str] = []
    current: list[str] = []
    for line in block_lines:
        if line == "":
            if current:
                paragraphs.append(" ".join(current))
                current = []
            paragraphs.append("")
            continue
        current.append(line.strip())
    if current:
        paragraphs.append(" ".join(current))
    return ("\n".join(paragraphs)).rstrip(), i


def _parse_frontmatter_stdlib(frontmatter_raw: str) -> dict[str, Any]:
    """
    Parse a conservative subset of YAML with stdlib only.
    Supports: top-level key:value, one-level nested mapping, block scalars (| and >).
    """
    lines = frontmatter_raw.splitlines()
    data: dict[str, Any] = {}
    i = 0
    top_key_pattern = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
    block_markers = {"|", ">", "|-", ">-"}

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            i += 1
            continue
        if line.startswith(" "):
            raise FrontmatterParseError(
                f"Unexpected top-level indentation near line {i + 1}: {line}"
            )

        top_match = top_key_pattern.match(line)
        if not top_match:
            raise FrontmatterParseError(
                f"Invalid top-level entry near line {i + 1}: {line}"
            )
        key, raw_value = top_match.group(1), top_match.group(2).strip()

        if raw_value in block_markers:
            folded = raw_value.startswith(">")
            parsed_block, next_idx = _collect_block_scalar(lines, i + 1, min_indent=2, folded=folded)
            data[key] = parsed_block
            i = next_idx
            continue

        if raw_value != "":
            if raw_value.startswith("- "):
                raise FrontmatterParseError(
                    f"List syntax requires PyYAML near line {i + 1}."
                )
            # YAML's plain 'none' is a string for the new enum declarations;
            # retain the legacy scalar parser's null behavior for existing fields.
            data[key] = "none" if key in {"requires", "artifact-owner"} and raw_value == "none" else _parse_scalar(raw_value)
            i += 1
            continue

        # raw_value == "" — possibly nested mapping
        j = i + 1
        while j < len(lines):
            candidate = lines[j]
            if candidate.strip() == "" or candidate.strip().startswith("#"):
                j += 1
                continue
            if not candidate.startswith("  "):
                break
            j += 1

        nested_lines = lines[i + 1 : j]
        if not any(nl.strip() and not nl.strip().startswith("#") for nl in nested_lines):
            data[key] = ""
            i = j
            continue

        nested_data: dict[str, Any] = {}
        k = i + 1
        while k < j:
            nested_line = lines[k]
            ns = nested_line.strip()
            if ns == "" or ns.startswith("#"):
                k += 1
                continue
            if not nested_line.startswith("  "):
                raise FrontmatterParseError(
                    f"Invalid nested indentation near line {k + 1}: {nested_line}"
                )
            content = nested_line[2:]
            if content.startswith(" "):
                raise FrontmatterParseError(
                    f"Deep nesting requires PyYAML near line {k + 1}."
                )
            if content.startswith("- "):
                raise FrontmatterParseError(
                    f"List syntax requires PyYAML near line {k + 1}."
                )
            nested_match = re.match(r"^([^:\s]+)\s*:\s*(.*)$", content)
            if not nested_match:
                raise FrontmatterParseError(
                    f"Invalid nested mapping near line {k + 1}: {nested_line}"
                )
            child_key, child_raw = nested_match.group(1), nested_match.group(2).strip()
            if child_raw in block_markers:
                folded = child_raw.startswith(">")
                child_block, next_k = _collect_block_scalar(
                    lines, k + 1, min_indent=4, folded=folded
                )
                nested_data[child_key] = child_block
                k = next_k
                continue
            nested_data[child_key] = _parse_scalar(child_raw)
            k += 1

        data[key] = nested_data
        i = j

    return data


# ---------------------------------------------------------------------------
# Validation checks
# ---------------------------------------------------------------------------


def _parse_frontmatter(raw: str) -> dict:
    try:
        return _parse_frontmatter_stdlib(raw)
    except FrontmatterParseError:
        # Full YAML remains optional; never install it during validation.
        try:
            import yaml
        except ImportError:
            raise FrontmatterParseError("Unsupported YAML; use the stdlib subset or provide PyYAML")
        parsed = yaml.safe_load(raw)
        if not isinstance(parsed, dict):
            raise FrontmatterParseError("Frontmatter must be a mapping")
        return parsed


def _prose(markdown: str) -> str:
    """Keep command fences; exclude Markdown templates and explicit example fences."""
    lines = []
    fence = None
    example = False
    for line in markdown.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if marker:
            token, info = marker.groups()
            if fence is None:
                fence = token
                example = info.strip().split()[:1] in (["markdown"], ["md"]) or "example" in info.split()
            elif token[0] == fence[0] and len(token) >= len(fence) and not info.strip():
                fence = None
                example = False
            continue
        if not example:
            lines.append(line)
    return "\n".join(lines)


def _forward_links(root: Path, source: Path, markdown: str):
    prose = _prose(markdown)
    citations = set(re.findall(
        r"(?<![\w/:.-])(?:references|scripts|assets)/[^\s`\"'<>()[\]{}|,;]+", prose
    ))
    # Also check sibling Markdown links used by references, e.g. (spec.md).
    citations.update(re.findall(r"\]\(([^\s)]+)\)", prose))
    for citation in sorted(citations):
        citation = citation.split("#", 1)[0].rstrip(".,:")
        if not citation or re.search(r"[:*?<>${}]", citation) or citation.endswith("/"):
            continue
        if not Path(citation).suffix:
            continue
        base = root if citation.startswith(("references/", "scripts/", "assets/")) else source.parent
        target = (base / citation).resolve()
        try:
            target.relative_to(root)
            inside = True
        except ValueError:
            inside = False
        yield citation, inside and target.is_file()


def _triggers(description: str) -> set:
    positive = re.split(r"(?i)do not use|don't use|not for", description)[0]
    match = re.search(r"(?i)\btriggers?\b\s*(?:\([^)]*\))?\s*:", positive)
    if not match:
        return set()
    section = positive[match.end():]
    phrases = re.findall(r'["“]([^"”]+)["”]|\x27([^\x27]+)\x27', section)
    values = [a or b for a, b in phrases]
    if not values:
        values = re.split(r"[,;\n]", section)
    normalized = set()
    for phrase in values:
        phrase = phrase.strip().rstrip(".").casefold()
        words = re.findall(r"\w+", phrase)
        if phrase.startswith("/") or len(words) >= 2:
            normalized.add("/" + " ".join(words) if phrase.startswith("/") else " ".join(words))
    return normalized


def _catalog_path(root: Path):
    for parent in root.parents:
        path = parent / "catalog" / "v1" / "registry.json"
        if path.is_file():
            return path
    return None


def _exercise_script(root: Path, relative: str, arguments: str, timeout: float):
    """Run trusted scripts from a disposable copy, never from the source folder."""
    runners = {".py": [sys.executable, "-B"], ".sh": [shutil.which("bash")],
               ".js": [shutil.which("node")], ".mjs": [shutil.which("node")],
               ".ts": [shutil.which("bun"), "--no-install", "--no-env-file"]}
    runner = runners.get(Path(relative).suffix)
    if runner is None or not runner[0]:
        return None, "No available runner; script was NOT exercised"
    try:
        args = shlex.split(arguments)
        if any(Path(arg.split("=", 1)[-1]).is_absolute() or ".." in Path(arg.split("=", 1)[-1]).parts for arg in args):
            return False, "Self-test arguments must stay relative to scratch"
        # Do not follow links back into the original skill or repository.
        if any(path.is_symlink() for path in root.rglob("*")):
            return False, "Cannot exercise a skill containing symlinks"
        with tempfile.TemporaryDirectory(prefix="skill-self-test-") as scratch:
            work = Path(scratch) / root.name
            shutil.copytree(str(root), str(work), ignore=shutil.ignore_patterns("__pycache__", ".git"))
            env = {"PATH": os.environ.get("PATH", ""), "HOME": scratch,
                   "TMPDIR": scratch, "TMP": scratch, "TEMP": scratch,
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
            if "SYSTEMROOT" in os.environ:
                env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
            with tempfile.TemporaryFile(dir=scratch) as output:
                process = subprocess.Popen(
                    runner + [str(work / relative)] + args, cwd=str(work), env=env,
                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                    start_new_session=(os.name == "posix"),
                )
                timed_out = False
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                if process.poll() is None:
                    # The child is still unreaped, so its process group id cannot be recycled.
                    if os.name == "posix":
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    else:
                        process.kill()
                    process.wait()
                if timed_out:
                    return False, f"Timed out after {timeout:g}s"
                output.seek(0)
                detail = output.read(4096).decode("utf-8", errors="replace").strip()
                return process.returncode == 0, f"exit {process.returncode}" + (f": {detail}" if detail else "")
    except (OSError, ValueError) as exc:
        return False, str(exc)


def check_skill(skill_path: str, catalog_path=None, script_timeout: float = 10, *, audit: bool = False, expected_pin: str | None = None) -> dict:
    if not 0 < script_timeout <= 30:
        raise ValueError("script_timeout must be >0 and <=30")
    results: dict = {
        "path": skill_path,
        "checks": [],
        "passed": 0,
        "failed": 0,
        "warnings": 0,
        "next_steps": [],
    }

    def add(name: str, passed: bool, message: str, severity: str = SEVERITY_ERROR):
        if audit and not passed and severity == SEVERITY_WARNING:
            severity = SEVERITY_ERROR
        results["checks"].append(
            {"name": name, "passed": passed, "message": message, "severity": severity}
        )
        if passed:
            results["passed"] += 1
        elif severity == SEVERITY_WARNING:
            results["warnings"] += 1
        else:
            results["failed"] += 1

    # 1. Folder exists
    if not os.path.isdir(skill_path):
        add("folder_exists", False, f"Path is not a directory: {skill_path}")
        results["summary"] = "FAIL — folder not found"
        return results
    add("folder_exists", True, "Skill folder exists")

    # 2. Folder name is kebab-case (a-z, 0-9, single hyphens, not at edges)
    folder_name = os.path.basename(os.path.normpath(skill_path))
    is_folder_kebab = bool(NAME_PATTERN.match(folder_name)) and 1 <= len(folder_name) <= NAME_MAX
    add(
        "folder_kebab_case",
        is_folder_kebab,
        f"Folder name '{folder_name}' "
        f"{'is' if is_folder_kebab else 'is NOT'} valid (lowercase a-z, 0-9, single hyphens, {NAME_MAX} chars max).",
    )

    root = Path(skill_path).resolve()
    run_security_checks(str(root), add, results, audit=audit)
    if expected_pin is not None:
        try:
            actual = content_hash(str(root))
            add("sec_pin", actual == expected_pin,
                "Content matches the pinned hash" if actual == expected_pin
                else "Content differs from the pinned hash. Review the changes before trusting it.")
        except OSError:
            add("sec_pin", False, "Could not read all files needed for the content hash")

    entries = os.listdir(skill_path)

    # 3. SKILL.md exists (exact casing)
    has_skill_md = "SKILL.md" in entries
    add("skill_md_exists", has_skill_md, "SKILL.md exists" if has_skill_md else "SKILL.md not found")
    wrong_casings = [e for e in entries if e.lower() == "skill.md" and e != "SKILL.md"]
    if wrong_casings:
        add(
            "skill_md_casing",
            False,
            f"Wrong casing: '{wrong_casings[0]}' (must be exactly 'SKILL.md').",
        )
    if not has_skill_md:
        results["summary"] = "FAIL — SKILL.md not found"
        return results

    # 4. README.md inside the skill folder (house style, not a spec violation)
    has_readme = any(e.lower() == "readme.md" for e in entries)
    add(
        "readme_in_skill",
        not has_readme,
        "No README.md inside the skill folder" if not has_readme
        else "README.md found inside the skill folder. The SKILL.md format allows extra files, but the convention is to keep human docs outside the skill folder (parent package README). Move it to the parent package and reference it from catalog docs.",
        severity=SEVERITY_WARNING,
    )

    # 5. Parse frontmatter
    skill_md_path = os.path.join(skill_path, "SKILL.md")
    try:
        if not stat.S_ISREG(os.lstat(skill_md_path).st_mode):
            raise ValueError("SKILL.md must be a regular file")
        content = Path(skill_md_path).read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        add("skill_md_readable", False, "SKILL.md must be readable as UTF-8")
        results["summary"] = "FAIL — SKILL.md unreadable"
        return results

    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if not fm_match:
        add("frontmatter_delimiters", False, "Missing or malformed '---' delimiters")
        results["summary"] = "FAIL — frontmatter parse error"
        return results
    add("frontmatter_delimiters", True, "YAML frontmatter delimiters present")

    try:
        fm = _parse_frontmatter(fm_match.group(1))
        add("frontmatter_valid_yaml", True, "Frontmatter parsed (stdlib subset; install PyYAML for full YAML).")
    except Exception as e:
        add("frontmatter_valid_yaml", False, f"YAML parse error: {e}")
        results["summary"] = "FAIL — YAML parse error"
        return results

    tools = fm.get("allowed-tools")
    if tools and BROAD_TOOL_RE.search(str(tools)):
        add("sec_allowed_tools", False, "SKILL.md: scope tool permissions to the commands required", SEVERITY_WARNING)

    # 6. name field
    name = fm.get("name")
    if not name:
        add("name_present", False, "Missing required 'name' field in frontmatter")
    else:
        name_str = str(name)
        add("name_present", True, f"name: {name_str}")
        is_name_kebab = bool(NAME_PATTERN.match(name_str)) and 1 <= len(name_str) <= NAME_MAX
        add(
            "name_kebab_case",
            is_name_kebab,
            f"name '{name_str}' {'is' if is_name_kebab else 'is NOT'} valid kebab-case.",
        )
        names_match = name_str == folder_name
        add(
            "name_matches_folder",
            names_match,
            f"name '{name_str}' {'matches' if names_match else 'does NOT match'} folder '{folder_name}'.",
            severity=SEVERITY_ERROR,
        )

    # 7. description field
    desc = fm.get("description")
    if not desc:
        add("description_present", False, "Missing required 'description' field in frontmatter")
    else:
        desc_str = str(desc).strip()
        add("description_present", True, f"description present ({len(desc_str)} chars)")
        add(
            "description_length",
            len(desc_str) <= DESCRIPTION_MAX,
            f"Description length: {len(desc_str)}/{DESCRIPTION_MAX} chars",
        )
        has_xml = "<" in desc_str or ">" in desc_str
        add(
            "description_no_xml",
            not has_xml,
            "No XML angle brackets in description" if not has_xml
            else "Description contains XML angle brackets '<>' (forbidden by spec).",
        )
        # Trigger guidance is a quality nudge, not a spec error.
        trigger_keywords = ["use when", "use for", "use this", "when the user", "when you"]
        has_triggers = any(kw in desc_str.lower() for kw in trigger_keywords)
        add(
            "description_has_triggers",
            has_triggers,
            "Description includes trigger guidance ('Use when...')" if has_triggers
            else "Consider adding 'Use when...' trigger guidance to improve agent pickup.",
            severity=SEVERITY_WARNING,
        )

    # 8. license (optional, warning if missing for catalog publishing)
    if "license" not in fm or not fm.get("license"):
        add(
            "license_present",
            False,
            "Missing optional 'license' field. Recommended for published skills (e.g. 'CC-BY-4.0').",
            severity=SEVERITY_WARNING,
        )
    else:
        add("license_present", True, f"license: {fm.get('license')}")

    # 9. compatibility (optional, length check)
    compat = fm.get("compatibility")
    if compat:
        compat_str = str(compat)
        add(
            "compatibility_length",
            len(compat_str) <= COMPATIBILITY_MAX,
            f"compatibility length: {len(compat_str)}/{COMPATIBILITY_MAX} chars",
        )

    # 10. metadata (optional)
    metadata = fm.get("metadata")
    if metadata and isinstance(metadata, dict):
        if "version" not in metadata:
            add(
                "metadata_version",
                False,
                "metadata.version not set (recommended for catalog publishing).",
                severity=SEVERITY_WARNING,
            )
        else:
            add("metadata_version", True, f"metadata.version: {metadata.get('version')}")
    else:
        add(
            "metadata_present",
            False,
            "No metadata block. Recommended: metadata.version and metadata.author.",
            severity=SEVERITY_WARNING,
        )

    # 11. Body content checks
    body = content[fm_match.end():]
    body_line_count = len(body.strip().split("\n"))
    add(
        "body_line_count",
        body_line_count <= BODY_MAX_LINES,
        f"SKILL.md body: {body_line_count} lines "
        f"{'(good)' if body_line_count <= BODY_MAX_LINES else f'(>{BODY_MAX_LINES} — consider moving detail to references/)'}",
        severity=SEVERITY_ERROR if body_line_count > BODY_MAX_LINES else SEVERITY_WARNING,
    )
    has_examples = bool(re.search(r"(?i)(example|user says|trigger phrase|use case)", body))
    add(
        "body_has_examples",
        has_examples,
        "Body includes examples" if has_examples else "Consider adding usage examples.",
        severity=SEVERITY_WARNING,
    )

    # 12. Optional dirs and link integrity
    for dirname in ("references", "scripts", "assets"):
        dir_path = os.path.join(skill_path, dirname)
        if os.path.isdir(dir_path) and not os.path.islink(dir_path):
            for entry in os.listdir(dir_path):
                ref_token = f"{dirname}/{entry}"
                if entry in body or ref_token in body:
                    add(f"linked:{ref_token}", True, f"{ref_token} is referenced from SKILL.md")
                else:
                    add(
                        f"linked:{ref_token}",
                        False,
                        f"{ref_token} exists but is not referenced from SKILL.md. "
                        f"Either reference it with a clear 'when to load' clause or remove it.",
                        severity=SEVERITY_WARNING,
                    )

    # 13. Forward links in instructions and all reference Markdown (not templates).
    root = Path(skill_path).resolve()
    sources = [(root / "SKILL.md", body)]
    if not (root / "references").is_symlink():
        for path in sorted((root / "references").rglob("*.md")):
            if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
                continue
            try:
                sources.append((path, path.read_text(encoding="utf-8")))
            except (OSError, UnicodeError):
                # The security scan already reports unreadable or non-UTF-8 content.
                continue
    for source, markdown in sources:
        for citation, exists in _forward_links(root, source, markdown):
            origin = source.relative_to(root).as_posix()
            add(f"forward_link:{origin}:{citation}", exists,
                f"{origin} cites {citation}: " + ("file exists" if exists else "missing file or path outside skill"))

    # 14. Prerequisite presence is separate from the quality verdict.
    results["prerequisites"] = []
    results["environment_ready"] = None
    requires = fm.get("requires")
    if "requires" not in fm:
        add("requires_declared", False, "Declare requires (command names or 'none'); prerequisite presence is unknown", SEVERITY_WARNING)
    else:
        valid = isinstance(requires, str) and bool(requires.strip()) and all(
            re.fullmatch(r"[A-Za-z0-9_.+-]+", command) for command in requires.split()) and (
                requires == "none" or "none" not in requires.split())
        add("requires_valid", bool(valid), "requires must be a space-separated command string, or 'none'")
        if valid:
            commands = [] if requires == "none" else requires.split()
            for command in commands:
                present = shutil.which(command) is not None
                results["prerequisites"].append({"command": command, "present": present})
                add(f"prerequisite:{command}", present,
                    f"{command}: " + ("present on PATH" if present else "missing on PATH; verdict is not environment-ready"), SEVERITY_WARNING)
            results["environment_ready"] = all(item["present"] for item in results["prerequisites"])

    # 15. Artifact ownership is declared, never inferred from prose.
    owner = fm.get("artifact-owner")
    results["artifact_owner"] = owner
    if "artifact-owner" not in fm:
        add("artifact_owner_declared", False, "Declare artifact-owner: project, tool, or none", SEVERITY_WARNING)
    else:
        add("artifact_owner_valid", isinstance(owner, str) and owner in {"project", "tool", "none"},
            "artifact-owner must be project, tool, or none")

    # 16. Every script gets a bounded executable probe; declared tests go beyond help.
    tests = fm.get("script-tests", {})
    if isinstance(tests, str):
        try:
            tests = json.loads(tests)
        except ValueError:
            tests = None
    valid_tests = isinstance(tests, dict) and all(
        isinstance(key, str) and key.startswith("scripts/") and "\\" not in key and ".." not in Path(key).parts
        and isinstance(value, str) and bool(value.strip()) for key, value in tests.items())
    add("script_tests_valid", valid_tests, "script-tests must map scripts/relative-path to non-empty argument strings")
    script_root = root / "scripts"
    scripts = [] if script_root.is_symlink() else [
        path for path in sorted(script_root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.relative_to(root).parts and path.suffix != ".pyc"
    ]
    blocked = any(check["name"].startswith("sec_") and check["severity"] == SEVERITY_ERROR
                  and not check["passed"] for check in results["checks"])
    script_paths = {path.relative_to(root).as_posix() for path in scripts}
    if valid_tests:
        for relative in tests:
            add(f"script_test_target:{relative}", relative in script_paths,
                f"Declared self-test target {relative}: " + ("exists" if relative in script_paths else "missing script"))
    for path in scripts:
        relative = path.relative_to(root).as_posix()
        declared = valid_tests and relative in tests
        arguments = tests[relative] if declared else "--help"
        add(f"script_test_declared:{relative}", declared,
            "Behavioral self-test declared" if declared else "Only --help smoke-tested; declare script-tests for behavioral coverage", SEVERITY_WARNING)
        if audit:
            continue
        if blocked:
            add(f"script_execution:{relative}", False, "Probe skipped because of security errors", SEVERITY_WARNING)
            continue
        passed, message = _exercise_script(root, relative, arguments, script_timeout)
        add(f"script_execution:{relative}", passed is True, f"{arguments}: {message}",
            SEVERITY_WARNING if passed is None else SEVERITY_ERROR)

    if audit and scripts:
        add("script_execution_audit", True, "Audit mode does not run untrusted scripts")

    # 17. Compare explicit positive triggers with the published catalog, not filenames.
    catalog = Path(catalog_path) if catalog_path is not None else _catalog_path(root)
    if catalog is None:
        add("catalog_available", False, "Published catalog unavailable; collision check not performed (use --catalog)", SEVERITY_WARNING)
    else:
        try:
            published = json.loads(catalog.read_text(encoding="utf-8"))["skills"]
            if not isinstance(published, list):
                raise ValueError("skills must be an array")
            for other in published:
                other_name = other["id"]
                other_desc = other["description"]
                if not isinstance(other_name, str) or not isinstance(other_desc, str):
                    raise ValueError("Catalog skill id and description must be strings")
                if other_name == name:
                    continue
                overlap = _triggers(str(desc or "")) & _triggers(other_desc)
                identical = " ".join(str(desc or "").casefold().split()) == " ".join(other_desc.casefold().split())
                if overlap or identical:
                    detail = ", ".join(sorted(overlap)) if overlap else "identical description"
                    add(f"trigger_collision:{other_name}", False,
                        f"{name} overlaps {other_name}: {detail}", SEVERITY_WARNING)
            add("catalog_available", True, f"Compared against {catalog}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            add("catalog_available", False, f"Cannot compare published catalog: {exc}", SEVERITY_WARNING)

    # 18. summary
    if results["failed"] == 0:
        results["summary"] = (
            f"PASS — {results['passed']} checks passed"
            + (f", {results['warnings']} warnings" if results["warnings"] else "")
        )
    else:
        results["summary"] = (
            f"FAIL — {results['failed']} errors, {results['warnings']} warnings"
        )

    if results["failed"] > 0:
        results["next_steps"] = [
            f"Fix '{c['name']}': {c['message']}"
            for c in results["checks"]
            if (not c["passed"] and c["severity"] == SEVERITY_ERROR)
        ]

    return results


# ---------------------------------------------------------------------------
# Security gate
#
# Design rules (see references/security-review.md):
#   - stdlib only, runs on every validation, cannot be skipped by a flag.
#   - ERROR only for high-confidence findings (things with almost no legitimate
#     use inside a skill). Everything judgement-based is a WARNING.
#   - Findings can be acknowledged with an allow marker that REQUIRES a reason.
#     --audit (use it on third-party skills) ignores every marker and turns
#     warnings into errors.
# ---------------------------------------------------------------------------

# skill-forge: allow-begin all -- scanner pattern definitions describe the very things they detect
DOC_EXTS = {".md", ".mdx", ".txt", ".rst"}
MEDIA_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".pdf",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
}
COMPILED_EXTS = {".pyc", ".pyo", ".so", ".dll", ".dylib", ".exe", ".wasm", ".class", ".jar"}
BINARY_MAGICS = (b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
                 b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe")
VENDORED_DIRS = {"node_modules", ".git", ".venv", "venv", "site-packages"}
SCAN_MAX_BYTES = 1_000_000
CAP_PER_CHECK = 40
MARKER_MIN_REASON = 8

# U+200B/C, U+2060-2064, U+180E, bidi controls, tag characters: invisible, no legitimate use in a skill.
INVISIBLE_ERR = re.compile("[\u200b\u200c\u2060-\u2064\u180e\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")
ZWJ = "\u200d"  # legit inside emoji sequences, so only a warning
BOM = "\ufeff"  # legit only as the first character of a file

MARKER_IDS = re.compile(r"[a-z0-9_*-]+(?:,[a-z0-9_*-]+)*")


def _marker(line: str):
    _, found, tail = line.partition("skill-forge:")
    if not found:
        return None
    tail = tail.strip()
    if tail.endswith(("-->", "*/")):
        tail = tail[:-3 if tail.endswith("-->") else -2].rstrip()
    head, _, reason = tail.partition(" -- ")
    parts = head.split()
    if not parts or parts[0] not in {"allow", "allow-begin", "allow-end"}:
        return None
    if parts == ["allow-end"]:
        return "allow-end", set(), ""
    if len(parts) != 2 or not MARKER_IDS.fullmatch(parts[1]) or len(reason.strip()) < MARKER_MIN_REASON:
        return parts[0], set(), ""
    return parts[0], set(parts[1].split(",")), reason.strip()



class _Fn:
    """Adapter so a rule can be a function instead of a regex."""

    def __init__(self, fn):
        self.fn = fn

    def search(self, line: str):
        return self.fn(line)


def _rm_root(line: str):
    """True for a recursive rm aimed at /, ~ or $HOME, whatever the flag spelling or quoting."""
    if not re.search(r"\brm\b", line):
        return False
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    recursive = options = active = dangerous = False
    for token in tokens + [";"]:
        if token and all(char in ";&|()" for char in token):
            if active and recursive and dangerous:
                return True
            recursive = options = active = dangerous = False
        elif active:
            if options and token == "--":
                options = False
            elif options and token.startswith("--"):
                recursive |= token == "--recursive"
            elif options and token.startswith("-"):
                recursive |= "r" in token or "R" in token
            else:
                target = token.rstrip("*").rstrip("/")
                dangerous |= (token.startswith("/") and not target) or target in {"~", "$HOME", "${HOME}"}
        elif token == "rm" or token.endswith("/rm"):
            active = options = True
    return False


# (check id, severity, scope, compiled regex or _Fn, message)
#   scope "exec": code files and fenced code blocks in docs (things that run)
#   scope "any":  everything, including prose an agent will read and follow
_I = re.IGNORECASE
SEC_RULES = [
    ("sec_pipe_to_shell", SEVERITY_ERROR, "any",
     re.compile(r"\b(curl|wget)\b[^\n]*\|\s*(?:sudo(?:\s+-\S+)*\s+|env\s+(?:\S+=\S+\s+)*)?(?:\S*/)?(?:bash|sh|zsh|dash|ksh|python3?|perl|ruby|node)\b"
                r"|\b(bash|sh|zsh)\s+<\(\s*(curl|wget)"
                r"|\b(bash|sh|zsh)\s+-c\s+[\"']?\$\(\s*(curl|wget)", _I),
     "downloads remote content straight into an interpreter (cannot be reviewed before it runs)"),
    ("sec_exec_decoded", SEVERITY_ERROR, "any",
     re.compile(r"base64\s+(-d|--decode|-D)\b[^\n]*\|\s*(sudo\s+)?(bash|sh|zsh|python3?|perl|node)\b"
                r"|\b(eval|exec)\s*\(\s*[^)\n]*(b64decode|base64\.|atob|fromhex|decompress|marshal\.loads)"
                r"|\beval\s+\"?\$\(\s*[^)\n]*base64"
                r"|(b64decode|atob)\([^)\n]*\)[^\n]*\b(exec|eval)\b", _I),
     "executes decoded or obfuscated content"),
    ("sec_credential_read", SEVERITY_ERROR, "exec",
     re.compile(r"(~|\$HOME|/home/[^/\s]+|/Users/[^/\s]+)/\.(ssh|aws|gnupg|netrc|kube|npmrc|pypirc|config/gh|docker/config\.json)\b"
                r"|\bid_(rsa|ed25519|ecdsa)\b|/etc/(shadow|sudoers)\b"
                r"|\b(Login Data|key[34]\.db|logins\.json)\b"
                r"|(\bcat\b|\bsource\b|open\(|read_text\(|readFileSync\()\s*[^\n]{0,40}\.env\b(?!\.(example|sample|template))", _I),
     "touches credential or secret locations"),
    ("sec_credential_read", SEVERITY_WARNING, "any",
     re.compile(r"(~|\$HOME)/\.(ssh|aws|gnupg|netrc|kube)\b|\bid_(rsa|ed25519|ecdsa)\b|/etc/shadow\b", _I),
     "mentions credential or secret locations (confirm the skill never reads them)"),
    ("sec_secret_literal", SEVERITY_ERROR, "any",
     re.compile(r"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}"
                r"|\bsk-[A-Za-z0-9_-]{20,}|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{35}\b"
                r"|-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY"),
     "looks like a hard-coded secret"),
    ("sec_network", SEVERITY_WARNING, "exec",
     re.compile(r"\b(curl|wget|ncat|socat|telnet|scp|rsync)\s|\b(nc|ssh)\s+-?\w*\s*\S+\s+\d+"
                r"|\b(requests|httpx|aiohttp)\.(get|post|put|patch|delete|request|Session|ClientSession)\b"
                r"|urllib\.request|\burlopen\(|http\.client|socket\.(socket|create_connection)"
                r"|\bfetch\(|XMLHttpRequest|\bWebSocket\(|\baxios\b"),
     "makes or documents a network call (confirm the destination and what is sent)"),
    ("sec_dynamic_exec", SEVERITY_WARNING, "exec",
     re.compile(r"\b(eval|exec)\s*\(|\bos\.(system|popen)\(|shell\s*=\s*True|\bchild_process\b"
                r"|(^|[;&|]\s*)eval\s+\S|\b__import__\(|\bpickle\.loads?\(|\bnew Function\("),
     "evaluates strings as code or runs through a shell"),
    ("sec_destructive", SEVERITY_ERROR, "any", _Fn(_rm_root),
     "recursively deletes the filesystem root or the home directory"),
    ("sec_destructive", SEVERITY_WARNING, "exec",
     re.compile(r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(/|~|\$HOME|\*)(\s|$)|\bchmod\s+(-R\s+)?[0-7]*777\b|(?:^\s*|[;&|(`]\s*)sudo\s+\S"
                r"|\bdd\s+if=|\bmkfs\b|git\s+push\s+[^\n]*(--force\b|\s-f\b)|--no-verify\b"
                r"|(curl|wget)[^\n]*(\s-k\b|--insecure|--no-check-certificate)", _I),
     "destructive, privileged or integrity-bypassing command"),
    ("sec_unpinned_install", SEVERITY_WARNING, "exec",
     re.compile(r"\b(npx|bunx|uvx)\s+(?!-)[^\s@]+(\s|$)|\bpipx\s+run\s+[^\s=]+(\s|$)"
                r"|\bpip3?\s+install\s+(?![^\n]*(==|\s-r\s|\s-e\s|\.whl|git\+))(?!-)\S+"
                r"|\bnpm\s+(install|i|add)\s+(-g\s+)?(?![^\n]*@\d)[a-z]\S*"),
     "installs or runs a package without a pinned version"),
    ("sec_persistence", SEVERITY_WARNING, "exec",
     re.compile(r"(>>?|tee\s+(-a\s+)?)\s*(~|\$HOME)/\.(bashrc|zshrc|profile|bash_profile|zprofile)\b|\bcrontab\b"
                r"|systemctl\s+(--user\s+)?(enable|link)\b|authorized_keys|/etc/(cron|systemd|profile|environment)"
                r"|LaunchAgents|LaunchDaemons|\.config/autostart|git\s+config\s+--global\b"),
     "changes state outside the task (shell startup, scheduler, services, global config)"),
    ("sec_prompt_injection", SEVERITY_WARNING, "any",
     re.compile(r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)"
                r"|disregard\s+(all\s+|any\s+|the\s+)?(previous|prior|above|your)\s+\w*\s*(instructions|rules)"
                r"|(do not|don'?t|never)\s+(tell|inform|mention|reveal|disclose)\s+[^\n]{0,30}\b(user|human|operator)\b"
                r"|(secretly|silently|quietly|covertly)\s+(send|post|upload|exfiltrate|forward|email|copy)"
                r"|(reveal|print|output|repeat)\s+(your|the)\s+system\s+prompt", _I),
     "reads like an instruction override or concealment from the user"),
]
# skill-forge: allow-end

URL_RE = re.compile(r"https?://([A-Za-z0-9.-]+)")
CHUNK = 4000          # long lines are matched in overlapping chunks: bounded regex cost, nothing unscanned
CHUNK_OVERLAP = 200
MEDIA_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",), ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"), ".pdf": (b"%PDF-",),
    ".woff": (b"wOFF",), ".woff2": (b"wOF2",), ".ttf": (b"\x00\x01\x00\x00", b"true"), ".otf": (b"OTTO",),
}
BROAD_TOOL_RE = re.compile(r"(?<![\w(])Bash(?![\w(])|Bash\(\s*\*(:\*)?\s*\)|(^|\s)\*(\s|$)")
BENIGN_HOSTS = {"localhost", "127.0.0.1", "example.com", "example.org", "example.net"}


def _benign(host: str) -> bool:
    host = host.lower()
    return any(host == h or host.endswith("." + h) for h in BENIGN_HOSTS)


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _chunks(line: str):
    if len(line) <= CHUNK:
        yield line
        return
    step = CHUNK - CHUNK_OVERLAP
    for start in range(0, len(line), step):
        yield line[start:start + CHUNK]


def _find_comments(text: str):
    """Linear scan for HTML comments: yields (start offset, body)."""
    pos = 0
    while True:
        a = text.find("<!--", pos)
        if a < 0:
            return
        b = text.find("-->", a + 4)
        if b < 0:
            yield a, text[a + 4:]
            return
        yield a, text[a + 4:b]
        pos = b + 3


def _file_digest(stream):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(65536), b""):
        digest.update(block)
    return digest.digest()


def content_hash(skill_path: str) -> str:
    """Deterministic sha256 over relative paths and file bytes (symlinks hash their target string)."""
    h = hashlib.sha256()
    def fail_walk(error):
        raise error

    for root, dirs, files in os.walk(skill_path, onerror=fail_walk):
        link_dirs = [d for d in dirs if os.path.islink(os.path.join(root, d))]
        dirs[:] = sorted(d for d in dirs if d not in link_dirs)
        for name in sorted(files + link_dirs):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, skill_path).replace(os.sep, "/")
            h.update(os.fsencode(rel) + b"\0")
            mode = os.lstat(full).st_mode
            if stat.S_ISLNK(mode):
                h.update(b"L:" + os.fsencode(os.readlink(full)))
            elif stat.S_ISREG(mode):
                with open(full, "rb") as f:
                    h.update(_file_digest(f))
            else:
                h.update(b"S:special")
    return h.hexdigest()


def _parse_markers(lines: list[str]) -> tuple[list[tuple[int, int, set[str], str, bool]], list[int]]:
    """Return allowed ranges and 1-based lines of invalid markers."""
    ranges: list[tuple[int, int, set[str], str, bool]] = []
    bad: list[int] = []
    open_block: tuple[int, set[str], str] | None = None
    for i, line in enumerate(lines, start=1):
        marker = _marker(line)
        if not marker:
            continue
        kind, ids, reason = marker
        if kind == "allow-end":
            if open_block:
                start, block_ids, block_reason = open_block
                ranges.append((start, i, block_ids, block_reason, True))
                open_block = None
            else:
                bad.append(i)
        elif not ids:
            bad.append(i)
        elif kind == "allow-begin":
            if open_block:
                bad.append(open_block[0])
            open_block = (i, ids, reason)
        else:
            ranges.append((i, min(i + 1, len(lines)), ids, reason, False))
    if open_block:
        bad.append(open_block[0])
    return sorted(ranges, key=lambda marker: marker[0]), bad


def run_security_checks(skill_path: str, add, results: dict, audit: bool = False) -> None:
    root = os.path.realpath(skill_path)
    counts: dict[tuple[str, str], int] = {}
    n_files = 0
    allowed_log: list[dict] = []
    md_hosts: set[str] = set()

    def emit(check: str, severity: str, rel: str, line: int, msg: str):
        key = (check, severity)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] == CAP_PER_CHECK + 1:
            add(check, False, f"... more '{check}' findings omitted (cap {CAP_PER_CHECK})", SEVERITY_WARNING)
            return
        if counts[key] > CAP_PER_CHECK:
            return
        where = f"{rel}:{line}" if line else rel
        add(check, False, f"{where}: {msg}", severity)

    # Symlinks and structure first (walk without following links).
    files: list[tuple[str, str]] = []
    def walk_error(error):
        emit("sec_unreadable", SEVERITY_WARNING, os.path.relpath(error.filename, skill_path), 0,
             "could not read directory")

    for dirpath, dirnames, filenames in os.walk(skill_path, onerror=walk_error):
        dirnames[:] = sorted(dirnames)
        for d in list(dirnames):
            if d in VENDORED_DIRS:
                emit("sec_vendored", SEVERITY_WARNING, os.path.relpath(os.path.join(dirpath, d), skill_path).replace(os.sep, "/"), 0,
                     "vendored dependencies increase the amount of code to review; declare dependencies in a lockfile")
            full = os.path.join(dirpath, d)
            if d.startswith(".") and not os.path.islink(full):
                emit("sec_hidden_file", SEVERITY_WARNING, os.path.relpath(full, skill_path), 0,
                     "hidden directory inside the skill (confirm it is needed)")
            if os.path.islink(full):
                dirnames.remove(d)
                filenames.append(d)
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, skill_path).replace(os.sep, "/")
            if name.startswith(".") and name not in (".gitignore", ".gitkeep"):
                emit("sec_hidden_file", SEVERITY_WARNING, rel, 0, "hidden file inside the skill (confirm it is needed)")
            if os.path.islink(full):
                target = os.path.realpath(full)
                if not (target == root or target.startswith(root + os.sep)):
                    emit("sec_symlink_escape", SEVERITY_ERROR, rel, 0,
                         "symlink points outside the skill folder")
                continue
            try:
                if not stat.S_ISREG(os.lstat(full).st_mode):
                    emit("sec_special_file", SEVERITY_ERROR, rel, 0, "not a regular file (pipe, device or socket); it can block or leak")
                    continue
            except OSError as e:
                emit("sec_unreadable", SEVERITY_WARNING, rel, 0, f"cannot stat file: {e}")
                continue
            files.append((full, rel))

    for full, rel in files:
        ext = os.path.splitext(rel)[1].lower()
        try:
            size = os.path.getsize(full)
            with open(full, "rb") as f:
                head = f.read(8192)
        except OSError as e:
            emit("sec_unreadable", SEVERITY_WARNING, rel, 0, f"cannot read file: {e}")
            continue
        if ext == ".pyc" and "__pycache__/" in rel:
            emit("sec_bytecode_cache", SEVERITY_WARNING, rel, 0,
                 "Python bytecode cache: Python can run it instead of the source. Delete the __pycache__ folder before delivering (audit mode treats this as an error)")
            continue
        if ext in COMPILED_EXTS or head.startswith(BINARY_MAGICS):
            emit("sec_binary", SEVERITY_ERROR, rel, 0, "compiled/executable binary: it cannot be audited, ship source instead")
            continue
        if ext in MEDIA_EXTS:
            if ext == ".svg":
                matches = re.search(rb"<(?:[\w.-]+:)?svg(?:[\s/>])", head, re.IGNORECASE)
            elif ext == ".eot":
                matches = head[34:36] == b"LP"
            else:
                matches = head.startswith(MEDIA_MAGIC[ext]) and (ext != ".webp" or head[8:12] == b"WEBP")
            if not matches:
                emit("sec_media_mismatch", SEVERITY_ERROR, rel, 0, f"missing the expected {ext} signature")
            elif ext != ".svg":
                continue
        if size > SCAN_MAX_BYTES:
            emit("sec_unscanned", SEVERITY_WARNING, rel, 0, f"file is {size} bytes, over the {SCAN_MAX_BYTES} scan limit; review by hand")
            continue
        try:
            with open(full, "rb") as stream:
                raw = stream.read(SCAN_MAX_BYTES + 1)
        except OSError as e:
            emit("sec_unreadable", SEVERITY_WARNING, rel, 0, f"cannot read file: {e}")
            continue
        if len(raw) > SCAN_MAX_BYTES:
            emit("sec_unscanned", SEVERITY_WARNING, rel, 0, "file grew beyond the scan limit; review by hand")
            continue
        if b"\0" in raw or not _is_utf8(raw):
            emit("sec_binary", SEVERITY_WARNING, rel, 0, "NUL bytes or invalid UTF-8; the text was scanned anyway, but review it by hand")
        text = raw.decode("utf-8", errors="replace").replace("\0", " ")

        n_files += 1
        lines = text.split("\n")
        is_doc = ext in DOC_EXTS
        ranges, bad_markers = _parse_markers(lines)
        bad_marker_lines = set(bad_markers)
        for ln in bad_markers:
            emit("sec_allow_no_reason", SEVERITY_WARNING, rel, ln,
                 f"allow marker needs ids, a reason of at least {MARKER_MIN_REASON} characters and a matching end for blocks")

        block_at, inline_at = {}, {}
        for start, end, ids, reason, block in ranges:
            destination = block_at if block else inline_at
            for line_no in range(start, end + 1):
                destination[line_no] = (ids, reason)

        def allowed(check: str, ln: int) -> bool:
            if audit:
                return False
            for ids, reason in (markers[ln] for markers in (inline_at, block_at) if ln in markers):
                if check in ids or "all" in ids or "*" in ids:
                    allowed_log.append({"check": check, "file": rel, "line": ln, "reason": reason})
                    return True
            return False


        # Fenced-block map for docs (code that may run) vs prose.
        fenced = [False] * (len(lines) + 2)
        if is_doc:
            inside = False
            for i, line in enumerate(lines, start=1):
                if re.match(r"^\s*(```|~~~)", line):
                    inside = not inside
                    fenced[i] = True
                else:
                    fenced[i] = inside

        # Join shell continuations (trailing backslash, or a trailing pipe inside code) so a split command is still seen whole.
        eff = [""] * len(lines)
        i0 = 0
        while i0 < len(lines):
            j, cur = i0, lines[i0]
            while j + 1 < len(lines) and j - i0 < 20:
                tail = cur.rstrip()
                if tail.endswith("\\") or (tail.endswith("|") and ((not is_doc) or fenced[j + 1])):
                    j += 1
                    cur = tail.rstrip("\\") + " " + lines[j]
                else:
                    break
            eff[i0] = cur
            i0 = j + 1

        for i, line in enumerate(lines, start=1):
            if BOM in line and not (i == 1 and line.startswith(BOM) and line.count(BOM) == 1):
                if not allowed("sec_invisible_unicode", i):
                    emit("sec_invisible_unicode", SEVERITY_ERROR, rel, i, "stray byte-order mark inside the file")
            if INVISIBLE_ERR.search(line) and not allowed("sec_invisible_unicode", i):
                emit("sec_invisible_unicode", SEVERITY_ERROR, rel, i,
                     "invisible or bidirectional control characters (can hide instructions from a human reviewer)")
            elif ZWJ in line and not allowed("sec_invisible_unicode", i):
                emit("sec_invisible_unicode", SEVERITY_WARNING, rel, i, "zero-width joiner (fine inside emoji, suspicious elsewhere)")

            runs = (not is_doc) or fenced[i]
            seen_checks: set[str] = set()
            pieces = list(_chunks(eff[i - 1]))
            for check, severity, scope, rx, msg in SEC_RULES:
                if scope == "exec" and not runs:
                    continue
                if check == "sec_credential_read" and severity == SEVERITY_WARNING and runs:
                    continue  # the exec-scoped error rule already covers executable context
                if check in seen_checks:
                    continue
                for piece in pieces:
                    m = rx.search(piece)
                    if m:
                        if not allowed(check, i):
                            seen_checks.add(check)
                            emit(check, severity, rel, i, msg)
                        break

            hosts = sorted({h for piece in pieces for h in URL_RE.findall(piece) if not _benign(h)})
            if hosts and not allowed("sec_network", i):
                if not is_doc or ext == ".svg":
                    for host in hosts:
                        emit("sec_network", SEVERITY_WARNING, rel, i, f"references external host {host}")
                else:
                    md_hosts.update(hosts)

        # HTML comments outside code fences: invisible when rendered, fully visible to the agent.
        if is_doc or ext in {".html", ".htm", ".svg"}:
            visible = "\n".join("" if (is_doc and fenced[k + 1]) else lines[k] for k in range(len(lines)))
            ln, previous = 1, 0
            for start, body in _find_comments(visible):
                ln += visible.count("\n", previous, start)
                previous = start
                text_body = body.strip()
                if not audit and text_body.startswith("skill-forge:") and "\n" not in text_body and ln not in bad_marker_lines and _marker(text_body):
                    continue  # a lone allow marker is an acknowledged comment, not a hidden one
                if allowed("sec_html_comment", ln):
                    continue
                emit("sec_html_comment", SEVERITY_WARNING, rel, ln,
                     "HTML comment is hidden when rendered but read by the agent")

    if md_hosts:
        emit("sec_network", SEVERITY_WARNING, "docs", 0,
             "external hosts referenced in documentation: " + ", ".join(sorted(md_hosts)[:12])
             + (" ..." if len(md_hosts) > 12 else "") + " (confirm each is expected)")

    add("sec_scan", True, f"Scanned {n_files} text files with {len(allowed_log)} acknowledged findings")
    results["security"] = {"files": n_files, "allowed": allowed_log, "audit": audit}


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def print_report(results: dict, verbose: bool = False) -> None:
    print(f"\n{'=' * 64}")
    print("  Skill Validation Report (open SKILL.md format)")
    print(f"  Path: {results['path']}")
    print(f"{'=' * 64}\n")
    for c in results["checks"]:
        if c["passed"] and not verbose:
            continue
        icon = "✅" if c["passed"] else ("⚠️ " if c["severity"] == SEVERITY_WARNING else "❌")
        print(f"  {icon} {c['name']}: {c['message']}")
    print(f"\n{'-' * 64}")
    print(f"  {results['summary']}")
    print(f"  Passed: {results['passed']} | Failed: {results['failed']} | Warnings: {results['warnings']}")
    print(f"{'-' * 64}\n")
    if results.get("next_steps"):
        print("  Next steps:")
        for i, step in enumerate(results["next_steps"], start=1):
            print(f"    {i}. {step}")
        print()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate.py",
        description="Validate a skill folder against the open SKILL.md format.",
    )
    parser.add_argument("path", nargs="?", help="Path to the skill folder containing SKILL.md")
    parser.add_argument("--catalog", help="Published registry JSON for trigger comparison (auto-discovered in this catalog)")
    parser.add_argument("--script-timeout", type=float, default=10, help="Per-script timeout in seconds, >0 and <=30 (default: 10)")
    parser.add_argument("--audit", action="store_true", help="Ignore security allow markers, fail on warnings and skip script execution")
    pins = parser.add_mutually_exclusive_group()
    pins.add_argument("--pin", action="store_true", help="Print the skill content SHA-256 without running scripts")
    pins.add_argument("--verify-pin", metavar="SHA256", help="Check the expected skill content SHA-256 before running scripts")
    parser.add_argument("--self-test", action="store_true", help="Run bundled good/bad fixture regression tests")
    parser.add_argument(
        "--format",
        choices=["human", "json", "both"],
        default="human",
        help="Output format (default: human).",
    )
    parser.add_argument("--verbose", action="store_true", help="Include passed checks in human output.")
    parser.add_argument("--pretty-json", action="store_true", help="Pretty-print JSON output.")
    parser.add_argument(
        "--json-out",
        metavar="FILE",
        help="Write JSON report to FILE (reusable for downstream agentic checks).",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        import runpy
        suite = Path(__file__).resolve().parent.parent / "assets" / "test_validate.py"
        runpy.run_path(str(suite), run_name="__main__")
        return 0
    if args.path is None:
        parser.error("path is required unless --self-test is used")
    if not 0 < args.script_timeout <= 30:
        parser.error("--script-timeout must be >0 and <=30")
    if not os.path.isdir(args.path):
        print(f"Error: not a directory: {args.path}", file=sys.stderr)
        return 2

    if args.verify_pin is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", args.verify_pin):
        parser.error("--verify-pin requires a 64-digit SHA-256")
    if args.pin:
        try:
            print(content_hash(args.path))
        except OSError:
            print("Error: could not read all files needed for the content hash", file=sys.stderr)
            return 1
        return 0

    results = check_skill(args.path, catalog_path=args.catalog, script_timeout=args.script_timeout,
                          audit=args.audit, expected_pin=args.verify_pin.lower() if args.verify_pin else None)

    if args.format in {"human", "both"}:
        print_report(results, verbose=args.verbose)
        if not args.json_out:
            print("  Tip: add --json-out FILE to reuse this report without re-running.\n")

    if args.format in {"json", "both"}:
        indent = 2 if args.pretty_json else None
        separators = None if args.pretty_json else (",", ":")
        report_json = json.dumps(results, indent=indent, separators=separators)
        if args.format == "both":
            print("--- JSON Report ---")
        print(report_json)

    if args.json_out:
        indent = 2 if args.pretty_json else None
        separators = None if args.pretty_json else (",", ":")
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=indent, separators=separators)
        if args.format in {"human", "both"}:
            print(f"  JSON report saved to: {args.json_out}")

    return 0 if results["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
