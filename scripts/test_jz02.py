"""Local checks for the 410 workflow. Run with Python 3 and PyYAML, without GitHub credentials."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/Build_高通410 imm.yml").read_text())
STEPS = WORKFLOW["jobs"]["build"]["steps"]


def step(key):
    return next(s for s in STEPS if s.get("id") == key or s["name"] == key)


def run_step(key, cwd, **env):
    return subprocess.run(["bash", "-eo", "pipefail", "-c", step(key)["run"]], cwd=cwd,
                          env={**os.environ, **env}, capture_output=True, text=True)


class WorkflowTests(unittest.TestCase):
    def test_inputs_and_defaults(self):
        # YAML 1.1 loaders parse the unquoted "on" key as True.
        inputs = WORKFLOW.get("on", WORKFLOW.get(True))["workflow_dispatch"]["inputs"]
        self.assertEqual(inputs["profile"]["default"], "ufi003")
        for name in ("bypass_router", "maoxiong_runtime"):
            self.assertEqual(inputs[name]["type"], "boolean")
            self.assertIs(inputs[name]["default"], False)
            self.assertIn(f"github.event.inputs.{name} || 'false'", WORKFLOW["env"][name.upper()])
        self.assertIn("inputs.profile || 'ufi003'", WORKFLOW["env"]["PROFILE"])
        self.assertLess(STEPS.index(step("options")), STEPS.index(step("Free Disk Space (Ubuntu)")))

    def test_all_profiles_and_combinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            for config in (ROOT / "config").glob("*.config"):
                for router in ("true", "false"):
                    for runtime in ("true", "false"):
                        with self.subTest(profile=config.stem, router=router, runtime=runtime):
                            summary.write_text("")
                            result = run_step("options", ROOT, PROFILE=config.stem, BYPASS_ROUTER=router,
                                              MAOXIONG_RUNTIME=runtime, GITHUB_STEP_SUMMARY=str(summary))
                            if config.stem == "jz02v10" or router == runtime == "false":
                                self.assertEqual(result.returncode, 0, result.stderr)
                                self.assertIn(f"{config.stem} · 旁路由增强 {router} · 猫熊运行依赖 {runtime}",
                                              summary.read_text())
                            else:
                                self.assertNotEqual(result.returncode, 0)
                                self.assertIn("仅支持 jz02v10", result.stdout)
                                self.assertFalse(summary.read_text())
            for profile, flag in (("unknown", "false"), ("jz02v10", "yes")):
                result = run_step("options", ROOT, PROFILE=profile, BYPASS_ROUTER=flag,
                                  MAOXIONG_RUNTIME="false", GITHUB_STEP_SUMMARY=str(summary))
                self.assertNotEqual(result.returncode, 0)

    def test_branch_build_only_uploads_artifacts(self):
        self.assertIn("github.ref == format('refs/heads/{0}', github.event.repository.default_branch)",
                      WORKFLOW["env"]["UPLOAD_RELEASE"])
        for name in ("Generate release tag", "Generate file list", "Upload firmware to release",
                     "Delete old workflow runs via GitHub API"):
            self.assertIn("env.UPLOAD_RELEASE == 'true'", step(name)["if"])
        self.assertIn("steps.compile.outputs.status == 'success'", step("organize")["if"])
        self.assertNotIn("UPLOAD_RELEASE", step("Upload firmware directory")["if"])

    def test_locked_revision_and_custom_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            for value in ("", "c1a009a", "abc\nextra=bad"):
                output.write_text("")
                result = run_step("lock", ROOT, GITHUB_OUTPUT=str(output), CUSTOM_HASH=value)
                if "\n" in value:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(output.read_text(), "")
                else:
                    expected = value or (ROOT / "upstream_lock.txt").read_text().strip()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_text().strip(), f"locked_hash={expected}")

    def test_summary_and_replayable_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tree = root / "openwrt"
            (tree / "scripts").mkdir(parents=True)
            shutil.copy(ROOT / "diy-part1.sh", root)
            feeds = tree / "scripts/feeds"
            feeds.write_text("""#!/bin/sh
case "$*" in
  "list -s -f") echo "src-git packages https://example.invalid/packages^deadbeef";;
  "list -s -d "*) echo "packages src-git deadbeef https://example.invalid/packages";;
  *) exit 1;;
esac
""")
            feeds.chmod(0o755)
            subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
            subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                            "commit", "-qm", "fixture", "--allow-empty"], cwd=tree, check=True)
            sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree, text=True)
            result = run_step("revisions", tree, GITHUB_STEP_SUMMARY=str(root / "summary"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((tree / "source.commit").read_text(), sha)
            report = (root / "summary").read_text()
            self.assertIn(sha.strip(), report)
            self.assertIn("packages | deadbeef", report)
            self.assertNotIn("https://", report)
            lock = tree / "feeds.lock"
            self.assertIn("^deadbeef", lock.read_text())
            shutil.copy(lock, root)
            for profile in ("jz02v10", "ufi003"):
                conf = tree / "feeds.conf.default"
                conf.write_text("original\n")
                result = run_step("Load custom feeds", root, GITHUB_WORKSPACE=tmp,
                                  PROFILE=profile, FEEDS_CONF=conf.name, DIY_P1_SH="diy-part1.sh")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(conf.read_text() == lock.read_text(), profile == "jz02v10")


if __name__ == "__main__":
    unittest.main()
