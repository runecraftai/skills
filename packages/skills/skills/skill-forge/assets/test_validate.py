"""Behavioral regression suite, runnable directly or via validate.py --self-test."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
VALIDATOR = ROOT / "scripts" / "validate.py"
FIXTURES = ROOT / "assets" / "fixtures"
spec = importlib.util.spec_from_file_location("skill_validator", str(VALIDATOR))
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class MechanismTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="forge-regression-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def copy_good(self):
        target = self.root / "good-skill"
        shutil.copytree(str(FIXTURES / "good-skill"), str(target))
        return target

    def check(self, path):
        return validator.check_skill(str(path), FIXTURES / "catalog.json", script_timeout=0.5)

    def errors(self, result):
        return {c["name"] for c in result["checks"] if not c["passed"] and c["severity"] == "error"}

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(VALIDATOR)] + list(args),
            capture_output=True, text=True, timeout=15,
        )

    def test_good_fixture_and_source_unchanged(self):
        good = self.copy_good()
        before = {p.relative_to(good): p.read_bytes() for p in good.rglob("*") if p.is_file()}
        result = self.check(good)
        self.assertEqual(self.errors(result), set(), result)
        self.assertTrue(result["environment_ready"])
        self.assertTrue(any(c["name"] == "script_execution:scripts/check.py" and c["passed"] for c in result["checks"]))
        after = {p.relative_to(good): p.read_bytes() for p in good.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    @unittest.skipUnless(os.name == "posix", "process groups are POSIX-only")
    def test_clean_exit_does_not_signal_a_reaped_process_group(self):
        good = self.copy_good()
        calls = []
        real_killpg = os.killpg

        def record(pid, sig):
            calls.append(pid)
            return real_killpg(pid, sig)

        with mock.patch.object(os, "killpg", record):
            result = self.check(good)
        self.assertEqual(self.errors(result), set(), result)
        self.assertEqual(calls, [])

    @unittest.skipUnless(os.name == "posix", "process groups are POSIX-only")
    def test_timeout_kills_the_unreaped_process_group(self):
        calls = []
        real_killpg = os.killpg

        def record(pid, sig):
            calls.append(sig)
            return real_killpg(pid, sig)

        with mock.patch.object(os, "killpg", record):
            result = self.check(FIXTURES / "bad-skill")
        messages = {c["name"]: c["message"] for c in result["checks"]}
        self.assertEqual(messages["script_execution:scripts/slow.py"], "--self-test: Timed out after 0.5s")
        self.assertEqual(calls, [signal.SIGKILL])

    def test_bad_fixture_names_missing_body_reference_script_and_timeout(self):
        result = self.check(FIXTURES / "bad-skill")
        self.assertEqual(self.errors(result), {
            "forward_link:SKILL.md:references/missing.md",
            "forward_link:references/guide.md:scripts/absent.py",
            "script_execution:scripts/broken.py",
            "script_execution:scripts/slow.py",
        })
        messages = {c["name"]: c["message"] for c in result["checks"]}
        self.assertIn("ImportError: deliberately broken fixture", messages["script_execution:scripts/broken.py"])
        self.assertEqual(messages["script_execution:scripts/slow.py"], "--self-test: Timed out after 0.5s")

    def test_cli_json_exit_codes_and_json_out(self):
        output = self.root / "report.json"
        good = self.cli(str(FIXTURES / "good-skill"), "--format", "json", "--json-out", str(output))
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout), json.loads(output.read_text()))
        bad = self.cli(str(FIXTURES / "bad-skill"), "--format", "json", "--script-timeout", "0.5")
        self.assertEqual(bad.returncode, 1, bad.stderr)
        self.assertEqual(len(self.errors(json.loads(bad.stdout))), 4)

    def test_collision_names_both_skills_and_does_not_fail(self):
        result = self.check(FIXTURES / "good-skill")
        collision = next(c for c in result["checks"] if c["name"] == "trigger_collision:skill-forge")
        self.assertEqual(collision["severity"], "warning")
        self.assertIn("good-skill overlaps skill-forge: /forge", collision["message"])
        self.assertEqual(result["failed"], 0)
        self.assertFalse(any(c["name"] == "trigger_collision:unrelated-fixture" for c in result["checks"]))

    def test_triggering_prose_is_not_mistaken_for_a_trigger_label(self):
        self.assertEqual(
            validator._triggers("Improves triggering accuracy. Lifecycle: DESIGN. EN triggers: /forge, create a skill."),
            {"/forge", "create a skill"},
        )

    def test_negative_triggers_do_not_collide(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace('"/forge"', '"/unique-fixture". Do NOT use for "/forge"'))
        self.assertFalse(any(c["name"].startswith("trigger_collision:") for c in self.check(good)["checks"]))

    def test_missing_and_unknown_prerequisites_are_not_a_ready_environment(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        original = doc.read_text()
        doc.write_text(original.replace("requires: python3", "requires: forge-nonexistent-command-528901"))
        result = self.check(good)
        self.assertFalse(result["environment_ready"])
        self.assertEqual(result["prerequisites"], [{"command": "forge-nonexistent-command-528901", "present": False}])
        self.assertEqual(result["failed"], 0)
        doc.write_text(original.replace("requires: python3\n", "").replace("artifact-owner: none\n", ""))
        result = self.check(good)
        self.assertIsNone(result["environment_ready"])
        self.assertEqual(result["failed"], 0)
        self.assertTrue({"requires_declared", "artifact_owner_declared"} <= {c["name"] for c in result["checks"] if not c["passed"]})

    def test_invalid_declarations_are_errors(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("requires: python3", "requires: true").replace("artifact-owner: none", "artifact-owner: random"))
        self.assertTrue({"requires_valid", "artifact_owner_valid"} <= self.errors(self.check(good)))

    def test_missing_script_test_target_is_error(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("  scripts/check.py: --self-test", "  scripts/missing.py: --self-test"))
        self.assertIn("script_test_target:scripts/missing.py", self.errors(self.check(good)))

    def test_legacy_script_gets_help_probe_and_coverage_warning(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("script-tests:\n  scripts/check.py: --self-test\n", ""))
        result = self.check(good)
        self.assertEqual(result["failed"], 0)
        coverage = next(c for c in result["checks"] if c["name"] == "script_test_declared:scripts/check.py")
        self.assertFalse(coverage["passed"])
        self.assertEqual(coverage["severity"], "warning")

    def test_scratch_home_temp_and_file_relative_writes(self):
        good = self.copy_good()
        (good / "scripts/check.py").write_text(
            "import os\nfrom pathlib import Path\n"
            "Path(__file__).with_name('local-proof').write_text('ok')\n"
            "assert Path.home() == Path(os.environ['TMPDIR'])\n"
            "assert Path.cwd().parent == Path.home()\n"
        )
        self.assertEqual(self.check(good)["failed"], 0)
        self.assertFalse((good / "scripts/local-proof").exists())

    def test_nested_script_executed(self):
        good = self.copy_good()
        nested = good / "scripts/nested"
        nested.mkdir()
        (nested / "broken.py").write_text("raise ImportError('nested failure')\n")
        self.assertIn("script_execution:scripts/nested/broken.py", self.errors(self.check(good)))

    def test_links_check_siblings_and_ignore_fenced_placeholders_and_urls(self):
        good = self.copy_good()
        (good / "references/guide.md").write_text(
            "[sibling](absent.md#heading)\n"
            "[external](https://example.invalid/references/absent.md)\n"
            "```md\nRun scripts/example.py\n```\nUse `scripts/*.py` as a glob.\n"
        )
        self.assertEqual(self.errors(self.check(good)), {"forward_link:references/guide.md:absent.md"})

    def test_command_fences_are_checked_unless_explicit_examples(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text() + "\n```bash\npython3 scripts/command-missing.py\n```\n"
                       + "\n```bash example\npython3 scripts/hypothetical.py\n```\n")
        self.assertEqual(self.errors(self.check(good)), {"forward_link:SKILL.md:scripts/command-missing.py"})

    @unittest.skipUnless(os.name == "posix", "POSIX symlink isolation")
    def test_symlink_execution_refused(self):
        good = self.copy_good()
        (good / "assets").mkdir()
        (good / "assets/outside").symlink_to(self.root)
        result = self.check(good)
        self.assertIn("sec_symlink_escape", self.errors(result))
        self.assertFalse(any(c["name"] == "script_execution:scripts/check.py" and c["passed"]
                             for c in result["checks"]))

    def test_catalog_missing_is_an_explicit_warning(self):
        result = validator.check_skill(str(FIXTURES / "good-skill"), self.root / "missing.json")
        check = next(c for c in result["checks"] if c["name"] == "catalog_available")
        self.assertFalse(check["passed"])
        self.assertEqual(check["severity"], "warning")
        self.assertEqual(result["failed"], 0)

    def test_stdlib_parser_supports_new_fields_without_yaml(self):
        parsed = validator._parse_frontmatter_stdlib(
            "requires: python3 git\nartifact-owner: project\nscript-tests:\n  scripts/check.py: --self-test\n"
        )
        self.assertEqual(parsed["script-tests"], {"scripts/check.py": "--self-test"})
        self.assertEqual(parsed["requires"], "python3 git")

    def test_json_scalar_script_tests_are_catalog_compatible(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("script-tests:\n  scripts/check.py: --self-test",
                       "script-tests: '" + json.dumps({"scripts/check.py": "--self-test"}) + "'"))
        self.assertEqual(self.check(good)["failed"], 0)
        doc.write_text(doc.read_text().replace("script-tests: '{", "script-tests: 'invalid{"))
        self.assertIn("script_tests_valid", self.errors(self.check(good)))

    def test_requires_none_and_invalid_mixed_none(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        original = doc.read_text()
        doc.write_text(original.replace("requires: python3", "requires: none"))
        result = self.check(good)
        self.assertTrue(result["environment_ready"])
        self.assertEqual(result["prerequisites"], [])
        doc.write_text(original.replace("requires: python3", "requires: none python3"))
        self.assertIn("requires_valid", self.errors(self.check(good)))

    def test_parent_relative_test_arguments_are_refused(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("scripts/check.py: --self-test", "scripts/check.py: --root=../../outside"))
        self.assertIn("script_execution:scripts/check.py", self.errors(self.check(good)))
        self.assertFalse((self.root.parent / "outside").exists())

    def test_cli_rejects_unbounded_timeout(self):
        for value in ("0", "-1", "31", "nan", "inf"):
            result = self.cli(str(FIXTURES / "good-skill"), "--script-timeout", value)
            self.assertEqual(result.returncode, 2, value)

    def test_existing_format_errors_still_fail(self):
        good = self.copy_good()
        doc = good / "SKILL.md"
        doc.write_text(doc.read_text().replace("name: good-skill", "name: Invalid--Name").replace(
            "description: Use when checking a mechanism fixture.", "description: <invalid> Use when checking a mechanism fixture."))
        self.assertTrue({"name_kebab_case", "name_matches_folder", "description_no_xml"} <= self.errors(self.check(good)))


class SecurityTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="forge-security-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "good-skill"
        shutil.copytree(FIXTURES / "good-skill", self.root)
        self.assets = self.root / "assets"
        self.assets.mkdir()

    def check(self, **kwargs):
        return validator.check_skill(str(self.root), FIXTURES / "catalog.json", **kwargs)

    def findings(self, **kwargs):
        return [check for check in self.check(**kwargs)["checks"]
                if check["name"].startswith("sec_") and not check["passed"]]

    def test_good_security_fixture(self):
        shutil.copyfile(FIXTURES / "security-good.md", self.assets / "guide.md")
        self.assertEqual(self.findings(), [])

    def test_bad_security_fixture_and_audit(self):
        shutil.copyfile(FIXTURES / "security-bad.md", self.assets / "guide.md")
        self.assertEqual([c["name"] for c in self.findings()], ["sec_network", "sec_network"])
        result = self.check()
        self.assertEqual(len(result["security"]["allowed"]), 6)
        findings = self.findings(audit=True)
        ids = {check["name"] for check in findings}
        self.assertTrue({"sec_pipe_to_shell", "sec_exec_decoded", "sec_credential_read",
                         "sec_destructive", "sec_html_comment"} <= ids)
        self.assertEqual(sum(c["name"] == "sec_pipe_to_shell" for c in findings), 2)
        self.assertEqual(sum(c["name"] == "sec_destructive" for c in findings), 2)
        self.assertTrue(all(c["severity"] == "error" for c in findings))

    def test_secret_is_reported_without_disclosing_value(self):
        sample = "gh" + "p_" + "A" * 36
        (self.assets / "sample.txt").write_text(sample)
        result = self.check()
        self.assertIn("sec_secret_literal", {c["name"] for c in result["checks"]})
        self.assertNotIn(sample, json.dumps(result))

    def test_bytecode_and_binary_media_and_invalid_text(self):
        cache = self.assets / "__pycache__"
        cache.mkdir()
        (cache / "demo.pyc").write_bytes(b"fixture")
        (cache / "source.txt").write_text(chr(0x2066))
        (self.assets / "compiled").write_bytes(b"\x7fELF")
        (self.assets / "bad.png").write_text("plain text")
        (self.assets / "actual.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.assets / "bad.txt").write_bytes(b"\xff\0" + chr(0x200b).encode())
        findings = self.findings()
        self.assertEqual({(c["name"], c["severity"]) for c in findings}, {
            ("sec_bytecode_cache", "warning"), ("sec_binary", "error"), ("sec_binary", "warning"),
            ("sec_media_mismatch", "error"), ("sec_invisible_unicode", "error"),
        })
        self.assertEqual(sum(c["name"] == "sec_invisible_unicode" for c in findings), 2)

    def test_warning_rules_and_host_suffix(self):
        # Construct snippets from fragments so this executable test source is clean.
        (self.assets / "commands.sh").write_text(
            "printf '%s\\n' https://" + "localhost.evil.io\n"
            + "eval" + "(text)\n"
            + "pip" + " install sample-project\n"
            + "systemctl" + " enable sample\n"
        )
        (self.assets / ".hidden").touch()
        (self.assets / "node_modules").mkdir()
        (self.assets / "node_modules" / "visible.txt").write_text(chr(0xe0001))
        doc = self.root / "SKILL.md"
        doc.write_text(doc.read_text().replace("requires: python3", "allowed-tools: Bash\nrequires: python3"))
        findings = self.findings()
        self.assertTrue({"sec_dynamic_exec", "sec_unpinned_install", "sec_persistence",
                         "sec_hidden_file", "sec_vendored", "sec_allowed_tools",
                         "sec_invisible_unicode", "sec_network"} <= {c["name"] for c in findings})
        self.assertTrue(any("localhost.evil.io" in c["message"] for c in findings))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO requires POSIX")
    def test_fifo_in_references_is_never_opened(self):
        os.mkfifo(self.root / "references" / "blocked.md")
        self.assertEqual({c["name"] for c in self.findings()}, {"sec_special_file"})

    @unittest.skipUnless(os.name == "posix", "POSIX symlink isolation")
    def test_directory_symlink_is_hashed_and_escape_rejected(self):
        link = self.assets / "link"
        link.symlink_to("..", target_is_directory=True)
        original = validator.content_hash(str(self.root))
        self.assertEqual(self.findings(expected_pin=original), [])
        link.unlink()
        link.symlink_to("../..", target_is_directory=True)
        self.assertNotEqual(original, validator.content_hash(str(self.root)))
        self.assertEqual({c["name"] for c in self.findings(expected_pin=original)},
                         {"sec_pin", "sec_symlink_escape"})

    def test_long_line_and_many_comments_complete_within_cli_deadline(self):
        late_control = chr(0x202e)
        (self.assets / "large.md").write_text(
            ("curl " * 90000) + late_control + "\n" + ("<!" + "-- hidden --" + ">\n") * 8000
        )
        result = subprocess.run(
            [sys.executable, "-B", str(VALIDATOR), str(self.root), "--audit", "--format", "json"],
            capture_output=True, text=True, timeout=8,
        )
        self.assertEqual(result.returncode, 1)
        checks = json.loads(result.stdout)["checks"]
        self.assertTrue(any(c["name"] == "sec_invisible_unicode" for c in checks))
        self.assertTrue(any(c["name"] == "sec_html_comment" and "omitted" in c["message"] for c in checks))

    def test_short_and_unterminated_markers_are_ignored(self):
        (self.assets / "bad.md").write_text(
            "skill-forge: " + "allow sec_invisible_unicode -- short\n" + chr(0x200c) + "\n"
            "skill-forge: " + "allow-begin sec_invisible_unicode -- no closing marker follows\n"
            + chr(0x2060) + "\n"
        )
        self.assertEqual([c["name"] for c in self.findings()].count("sec_allow_no_reason"), 2)
        self.assertEqual([c["name"] for c in self.findings()].count("sec_invisible_unicode"), 2)

    def test_audit_and_wrong_pin_never_execute_scripts(self):
        for options in ({"audit": True}, {"expected_pin": "0" * 64}):
            with mock.patch.object(validator, "_exercise_script") as exercise:
                self.check(**options)
                exercise.assert_not_called()

    def test_pin_cli_round_trip(self):
        def run(*options):
            return subprocess.run([sys.executable, "-B", str(VALIDATOR), str(self.root), *options],
                                  capture_output=True, text=True, timeout=10)

        pin = run("--pin")
        self.assertEqual(pin.returncode, 0)
        self.assertRegex(pin.stdout.strip(), r"^[0-9a-f]{64}$")
        self.assertEqual(run("--verify-pin", pin.stdout.strip()).returncode, 0)
        (self.assets / "change.txt").write_text("change")
        self.assertEqual(run("--verify-pin", pin.stdout.strip()).returncode, 1)


if __name__ == "__main__":
    unittest.main(argv=[str(Path(__file__))], verbosity=2)
