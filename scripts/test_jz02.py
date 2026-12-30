"""Local checks for the 410 workflow. Run with Python 3 and PyYAML, without GitHub credentials."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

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
        self.assertIn("inputs.profile || 'ufi003'", WORKFLOW["env"]["OPENSTICK_PROFILE"])
        self.assertLess(STEPS.index(step("options")), STEPS.index(step("Free Disk Space (Ubuntu)")))

    def test_make_reads_profile_from_target_config(self):
        # include/target.mk uses ?=, so even an empty exported PROFILE takes precedence.
        self.assertNotIn("PROFILE", WORKFLOW["env"])
        self.assertNotIn("PROFILE", WORKFLOW["jobs"]["build"].get("env", {}))
        env = dict(os.environ, OPENSTICK_PROFILE="jz02v10")
        env.pop("PROFILE", None)
        rules = """
include config/$(OPENSTICK_PROFILE).config
PROFILE ?= $(subst ",,$(CONFIG_TARGET_PROFILE))
check:
	@echo $(subst DEVICE_,,$(PROFILE)).manifest
"""
        result = subprocess.run(["make", "-f", "-", "check"], cwd=ROOT, input=rules, env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "openstick-jz02v10.manifest")

    def test_all_profiles_and_combinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            for config in (ROOT / "config").glob("*.config"):
                for router in ("true", "false"):
                    for runtime in ("true", "false"):
                        with self.subTest(profile=config.stem, router=router, runtime=runtime):
                            summary.write_text("")
                            result = run_step("options", ROOT, OPENSTICK_PROFILE=config.stem, BYPASS_ROUTER=router,
                                              MAOXIONG_RUNTIME=runtime, GITHUB_STEP_SUMMARY=str(summary),
                                              GITHUB_ENV=str(Path(tmp) / "env"))
                            if config.stem == "jz02v10" or router == runtime == "false":
                                self.assertEqual(result.returncode, 0, result.stderr)
                                suffix = ("-router" if router == "true" else "") + ("-runtime" if runtime == "true" else "")
                                self.assertEqual((Path(tmp) / "env").read_text().splitlines()[-1], "JZ02_VARIANT=" + suffix)
                                self.assertIn(f"{config.stem} · 旁路由增强 {router} · 猫熊运行依赖 {runtime}",
                                              summary.read_text())
                                self.assertEqual("通用 IPK" in summary.read_text(), config.stem == "jz02v10")
                                self.assertEqual("TProxy" in summary.read_text(), runtime == "true" and router == "false")
                                self.assertEqual("fw4" in summary.read_text(), router == "true")
                                self.assertEqual("Python" in summary.read_text(), runtime == "true")
                            else:
                                self.assertNotEqual(result.returncode, 0)
                                self.assertIn("仅支持 jz02v10", result.stdout)
                                self.assertFalse(summary.read_text())
            for profile, flag in (("unknown", "false"), ("jz02v10", "yes")):
                result = run_step("options", ROOT, OPENSTICK_PROFILE=profile, BYPASS_ROUTER=flag,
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

    def test_rust_override_is_scoped_and_rejects_unknown_recipe(self):
        self.assertIn("env.OPENSTICK_PROFILE == 'jz02v10'", step("rust_host")["if"])
        self.assertIn("env.MAOXIONG_RUNTIME == 'true'", step("rust_host")["if"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recipe = root / "feeds/packages/lang/rust/Makefile"
            recipe.parent.mkdir(parents=True)
            recipe.write_text("custom recipe\n")
            for sha, should_skip in [("a" * 40, True), ("95d9b913a278057ee0f1e5d10fa768d237075a40", False)]:
                (root / "feeds.lock").write_text("src-git packages https://github.com/immortalwrt/packages.git^" + sha + "\n")
                result = run_step("rust_host", root, GITHUB_WORKSPACE=str(ROOT), GITHUB_STEP_SUMMARY=str(root / "summary"))
                self.assertEqual(result.returncode == 0, should_skip)
                self.assertEqual(recipe.read_text(), "custom recipe\n")

    def test_cross_build_patch_requires_both_pinned_recipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rust = root / "feeds/packages/lang/rust/Makefile"
            crypto = root / "feeds/packages/lang/python/python-cryptography/Makefile"
            (root / "feeds.lock").write_text("src-git packages https://github.com/immortalwrt/packages.git^"
                                              "95d9b913a278057ee0f1e5d10fa768d237075a40\n")
            script = step("rust_host")["run"]
            for path, digest in [
                (rust, "6e428c8832c0d780ae2e434b421bd02e601ceb749b05438df6ba18927993d507"),
                (crypto, "9b36b9965eff666725eb1d05197dc516d210133face5bf5bd85a3ec8fadbef78"),
            ]:
                path.parent.mkdir(parents=True)
                path.write_text(path.parent.name + "\n")
                script = script.replace(digest, hashlib.sha256(path.read_bytes()).hexdigest())
            env = dict(GITHUB_WORKSPACE=str(ROOT), GITHUB_STEP_SUMMARY=str(root / "summary"))
            with patch.dict(step("rust_host"), run=script):
                original = crypto.read_bytes()
                crypto.write_text("other version\n")
                self.assertNotEqual(run_step("rust_host", root, **env).returncode, 0)
                self.assertFalse((crypto.parent / "patches").exists())
                self.assertEqual(rust.read_text(), "rust\n")
                crypto.write_bytes(original)
                result = run_step("rust_host", root, **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                name = "001-jz02-cffi-cross-include.patch"
                self.assertEqual((crypto.parent / "patches" / name).read_bytes(), (ROOT / "scripts" / name).read_bytes())
                self.assertIn("RUST_COMPONENTS", rust.read_text())

    def test_rust_makefile_uses_only_host_staging(self):
        rules = r"""
STAGING_DIR := /build/staging
HOST_BUILD_DIR := /build/work
DL_DIR := /build/dl
RUSTC_HOST_ARCH := x86_64-unknown-linux-gnu
RUSTC_TARGET_ARCH := aarch64-unknown-linux-musl
define Download
$$(info $$(component) $$(RUST_SHA256_$$(component)))
endef
include scripts/jz02-rust.mk
check:
	$(call Host/Prepare)
	$(call Host/Install)
"""
        result = subprocess.run(["make", "-n", "-f", "-", "check"], cwd=ROOT, input=rules,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.count('--prefix="/build/staging/host"'), 4)
        self.assertIn("rustc --target aarch64-unknown-linux-musl", result.stdout)
        self.assertIn("--crate-type cdylib", result.stdout)
        self.assertEqual(result.stdout.count("sha256sum -c -"), 4)
        self.assertLess(result.stdout.rindex("sha256sum -c -"), result.stdout.index("tar -xJf"))
        self.assertNotIn("download-ci-llvm", result.stdout)
        names = set()
        for line in result.stdout.splitlines()[:4]:
            name, digest = line.split()
            self.assertRegex(digest, "^[a-f0-9]{64}$")
            names.add(name)
        self.assertEqual(names, {"rustc-1.94.0-x86_64-unknown-linux-gnu", "cargo-1.94.0-x86_64-unknown-linux-gnu",
                                 "rust-std-1.94.0-x86_64-unknown-linux-gnu", "rust-std-1.94.0-aarch64-unknown-linux-musl"})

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
                                  OPENSTICK_PROFILE=profile, FEEDS_CONF=conf.name, DIY_P1_SH="diy-part1.sh")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(conf.read_text() == lock.read_text(), profile == "jz02v10")

    def test_image_summary_uses_actual_unpacked_sizes_and_manifest(self):
        self.assertIn("env.OPENSTICK_PROFILE == 'jz02v10'", step("sizes")["if"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = root / "release_files"
            release.mkdir()
            (root / "flash_package").mkdir()
            (root / "flash_package/boot.img").write_bytes(b"x" * 17)
            (root / "flash_package/system.img").write_bytes(b"x" * 250)
            (release / "JZ02 test.zip").write_bytes(b"x" * 92)
            (release / "device.manifest").write_text("pkg - 1.0\n\npkg-2 - 2.0\n")
            summary = root / "summary"
            result = run_step("sizes", root, FIRMWARE=str(release), GITHUB_STEP_SUMMARY=str(summary))
            self.assertEqual(result.returncode, 0, result.stderr)
            for entry in ("boot.img · 17 字节", "system.img · 250 字节", "JZ02 test.zip · 92 字节",
                          "device.manifest · 2 条记录"):
                self.assertIn(entry, summary.read_text())


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = self.root / "target/linux/msm89xx"
        self.target = self.board / "msm8916/target.mk"
        self.target.parent.mkdir(parents=True)
        self.target.write_text("SUBTARGET:=msm8916\n")
        (self.board / "Makefile").write_text("KERNEL_PATCHVER:=6.12\n")
        self.config = self.root / ".config"
        shutil.copy(ROOT / "config/jz02v10.config", self.config)
        self.kernel = self.board / "config-6.12"
        self.kernel.write_text("# CONFIG_IP_ADVANCED_ROUTER is not set\n")
        self.other = self.board / "config-6.6"
        self.other.write_text("# CONFIG_IP_ADVANCED_ROUTER is not set\n")

    def prepare(self, router="true", runtime="false", profile="jz02v10", expect=True):
        result = subprocess.run(["bash", str(ROOT / "diy-part2.sh")], cwd=self.root,
                                env={**os.environ, "OPENSTICK_PROFILE": profile, "BYPASS_ROUTER": router,
                                     "MAOXIONG_RUNTIME": runtime}, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, expect, result.stderr + result.stdout)
        return result.stderr

    def test_normalize_kernel_values_twice_without_touching_other_versions(self):
        keys = ["CONFIG_IP_ADVANCED_ROUTER", "CONFIG_IP_MULTIPLE_TABLES"]
        keep = "CONFIG_IPV6_MULTIPLE_TABLES=y\n# CONFIG_IP_MULTIPLE_TABLES_OTHER is not set\n"
        for case in ("", "# {} is not set\n", "{}=y\n", "{}=m\n# {} is not set\n{}=n\n{}=y\n"):
            with self.subTest(case=case):
                self.kernel.write_text(keep + "".join(case.replace("{}", key) for key in keys))
                self.prepare()
                first = self.kernel.read_text()
                self.assertEqual(first, keep + "".join(k + "=y\n" for k in keys))
                self.prepare()
                self.assertEqual(first, self.kernel.read_text())
                self.assertEqual(self.other.read_text(), "# CONFIG_IP_ADVANCED_ROUTER is not set\n")

    def test_router_packages_do_not_pull_in_client_or_runtime(self):
        before = self.config.read_text()
        self.prepare()
        after = self.config.read_text()
        for name in ("firewall4", "nftables-json", "ip-full", "kmod-nft-tproxy", "kmod-nft-nat",
                     "kmod-nft-socket"):
            self.assertEqual(after.splitlines().count("CONFIG_PACKAGE_" + name + "=y"), 1)
        self.assertEqual(set(after.splitlines()) - set(before.splitlines()),
                         {"CONFIG_PACKAGE_kmod-nft-tproxy=y", "CONFIG_PACKAGE_kmod-nft-socket=y"})

    def test_legacy_diy_caller_and_disabled_options_leave_configuration_untouched(self):
        self.kernel.unlink()
        before = self.config.read_bytes()
        self.prepare(router="false")
        subprocess.run(["bash", str(ROOT / "diy-part2.sh")], cwd=self.root,
                       env={"PATH": os.environ["PATH"]}, check=True)
        self.assertEqual(before, self.config.read_bytes())
        self.assertFalse(self.kernel.exists())

    def test_reject_mismatched_board_and_ambiguous_or_missing_kernel(self):
        before = self.config.read_bytes()
        self.assertIn("机型", self.prepare(profile="ufi003", expect=False))
        shutil.copy(ROOT / "config/ufi003.config", self.config)
        self.assertIn("机型", self.prepare(expect=False))
        self.config.write_bytes(before)
        makefile = self.board / "Makefile"
        for line in ("", "KERNEL_PATCHVER:=6.6\n", "KERNEL_PATCHVER:=6.12\nKERNEL_PATCHVER:=6.6\n"):
            makefile.write_text(line)
            self.assertIn("内核版本", self.prepare(expect=False))
        makefile.write_text("KERNEL_PATCHVER:=6.12\n")
        self.kernel.unlink()
        self.assertIn("板级", self.prepare(expect=False))
        self.assertEqual(before, self.config.read_bytes())

    def test_runtime_alone_and_combined_with_router(self):
        runtime = ("luci-base luci-lua-runtime rpcd jsonfilter ca-bundle ip-full python3-cryptography "
                   "python3-codecs python3-ctypes python3-yaml python3-logging python3-urllib python3-openssl "
                   "kmod-wcn36xx wpad-basic-openssl iwinfo rpcd-mod-iwinfo").split()
        original = self.kernel.read_bytes()
        for router in ("false", "true"):
            shutil.copy(ROOT / "config/jz02v10.config", self.config)
            self.prepare(router=router, runtime="true")
            lines = self.config.read_text().splitlines()
            self.assertEqual(self.kernel.read_bytes() == original, router == "false")
            self.assertEqual("CONFIG_PACKAGE_kmod-nft-tproxy=y" in lines, router == "true")
            for name in runtime:
                self.assertEqual(lines.count(f"CONFIG_PACKAGE_{name}=y"), 1)
            for name in ("python3", "luci-app-maoxiong", "mihomo"):
                self.assertNotIn(f"CONFIG_PACKAGE_{name}=y", lines)

    def test_custom_packages_merge_without_duplicates_or_setting_tokens(self):
        work = self.root / "openwrt"
        work.mkdir()
        shutil.copy(self.config, work)
        result = run_step("Install extra packages", self.root, OPENSTICK_PROFILE="jz02v10",
                          GITHUB_WORKSPACE=str(ROOT), BYPASS_ROUTER="false", MAOXIONG_RUNTIME="true",
                          GITHUB_ENV=str(self.root / "env"),
                          EXTRA_PACKAGES="python3-codecs,htop,libstdcpp,htop ip-full python3-codecs")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = (work / ".config").read_text().splitlines()
        for name in ("htop", "libstdcpp", "python3-codecs", "ip-full", "python3-yaml"):
            self.assertEqual(lines.count(f"CONFIG_PACKAGE_{name}=y"), 1)

        key, value = (self.root / "env").read_text().strip().split("=", 1)
        self.assertEqual(key, "JZ02_EXTRA_PACKAGES")
        self.assertEqual(set(value.split()), {"htop", "libstdcpp", "ip-full", "python3-codecs"})

    def check_config(self, extras=""):
        return subprocess.run(["python3", str(ROOT / "scripts/jz02.py"), "check"], cwd=self.root,
                              env={**os.environ, "OPENSTICK_PROFILE": "jz02v10", "BYPASS_ROUTER": "true",
                                   "MAOXIONG_RUNTIME": "true", "JZ02_EXTRA_PACKAGES": extras},
                              capture_output=True, text=True)

    def test_post_defconfig_rejects_missing_renamed_or_dropped_dependencies(self):
        self.prepare(runtime="true")
        (self.root / "tmp").mkdir()
        (self.root / "tmp/.packageinfo").write_text("Package: python3-cffi\nPackage: kmod-nf-tproxy-v2\n")
        with self.config.open("a") as f:
            f.write("\nCONFIG_PACKAGE_python3-cffi=m\n")
        result = self.check_config()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("python3-cffi 需要 =y，已定义", result.stderr)
        self.assertIn("kmod-nf-tproxy 需要 =y，找不到原包名", result.stderr)
        self.assertIn("libffi 需要 =y，软件源中缺少", result.stderr)
        self.config.write_text(self.config.read_text().replace("python3-cffi=m", "python3-cffi=y")
                               + "CONFIG_PACKAGE_kmod-nf-tproxy=y\nCONFIG_PACKAGE_libffi=y\nCONFIG_PACKAGE_python3-base=y\n")
        feeds = self.root / "files/etc/opkg/distfeeds.conf"
        feeds.parent.mkdir(parents=True)
        shutil.copy(ROOT / "files/etc/opkg/distfeeds.conf", feeds)
        with (self.root / "tmp/.packageinfo").open("a") as f:
            f.write("Package: python3-base\nSubmenu: Python\nVersion: 3.10.1-r2\n")
        result = self.check_config()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("内核源", result.stdout)
        self.assertIn("用户态", result.stdout)
        self.assertNotIn("https://", result.stdout)
        self.assertIn('scripts/jz02.py" check', step("config")["run"].split("make defconfig")[1])

    def test_packages_pin_is_scoped_to_known_core_and_honors_user_sources(self):
        tree = self.root / "openwrt"
        tree.mkdir()
        git = self.root / "git"
        git.write_text('#!/bin/sh\necho "$TEST_HASH"\n')
        git.chmod(0o755)
        shutil.copy(ROOT / "diy-part1.sh", self.root)
        source = "src-git packages https://github.com/immortalwrt/packages.git\n"
        conf = tree / "feeds.conf.default"
        for runtime, hash_value, custom, pinned in (
            ("true", "7fe583d96eabe34efdc2f764a6f413a56e687eca", False, True),
            ("false", "7fe583d96eabe34efdc2f764a6f413a56e687eca", False, False),
            ("true", "another-revision", False, False),
            ("true", "7fe583d96eabe34efdc2f764a6f413a56e687eca", True, False),
        ):
            conf.write_text(source)
            if custom:
                (self.root / conf.name).write_text(source)
            result = run_step("Load custom feeds", self.root, PATH=f"{self.root}:{os.environ['PATH']}",
                              OPENSTICK_PROFILE="jz02v10", DIY_P1_SH="diy-part1.sh", FEEDS_CONF=conf.name,
                              TEST_HASH=hash_value, MAOXIONG_RUNTIME=runtime, GITHUB_WORKSPACE=str(self.root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual("^95d9b913" in conf.read_text(), pinned)
            self.assertIn("src-git smpackage", conf.read_text())


    def test_resolved_python_version_and_user_packages_after_defconfig(self):
        self.prepare(runtime="true")
        with self.config.open("a") as f:
            f.write("\nCONFIG_PACKAGE_python3-cffi=y\nCONFIG_PACKAGE_kmod-nf-tproxy=y\nCONFIG_PACKAGE_libffi=y\nCONFIG_PACKAGE_python3-base=y\n")
        info = self.root / "tmp/.packageinfo"
        info.parent.mkdir()
        info.write_text("Package: python3-base\nPackage: other\nVersion: 3.11.1\n")
        self.assertIn("无法确认", self.check_config().stderr)
        info.write_text("Package: python3-base\nVersion: 3.9.18-r1\n")
        self.assertIn("3.10", self.check_config().stderr)
        info.write_text("Package: python3-base\nVersion: 3.14.4-r1\nPackage: htop\n")
        self.assertIn("htop 需要 =y，已定义", self.check_config("htop ip-full").stderr)
        with self.config.open("a") as f:
            f.write("CONFIG_PACKAGE_htop=y\n")
        result = self.check_config("htop ip-full htop")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
