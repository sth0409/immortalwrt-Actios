"""Exercise the image checks without a full toolchain or a mounted filesystem."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import verify_jz02 as v
from test_jz02 import ROOT, run_step, step


class ImageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = patch.dict(os.environ, OPENSTICK_PROFILE="jz02v10", BYPASS_ROUTER="true",
                         MAOXIONG_RUNTIME="true", JZ02_EXTRA_PACKAGES="")
        env.start()
        self.addCleanup(env.stop)
        shutil.copy(ROOT / "config/jz02v10.config", ".config")
        self.tree = Path("build_dir/target-aarch64_generic_musl/linux-msm89xx_msm8916/linux-6.12.85/.config")
        self.tree.parent.mkdir(parents=True)
        self.settings = {key: "y" for key in v.ROUTING | {"CONFIG_NF_NAT_REDIRECT"}}
        self.settings.update(dict.fromkeys(v.MODULES, "m"))
        self.modules = set(v.MODULES.values())
        self.packages = dict.fromkeys(v.required_packages(True, True), "1.0")
        self.packages.update({"kernel": "6.12.85~abcdef-r1", "python3-base": "3.14.4-r1"})
        self.installed = dict(self.packages)
        self.lua = b"dispatcher"
        self.version = {"revision": "r1-7fe583d96e", "board": v.DEVICE, "target": v.TARGET}
        self.prefix = v.OUT / "immortalwrt-msm89xx-msm8916-openstick-jz02v10"
        v.OUT.mkdir(parents=True)
        Path("source.commit").write_text("7fe583d96e" + "a" * 30)
        Path("feeds.lock").write_text("src-git packages https://example.invalid^" + "a" * 40 + "\n")
        shutil.copy("feeds.lock", v.OUT / "feeds.buildinfo")
        (v.OUT / "config.buildinfo").write_text("CONFIG_TARGET_msm89xx_msm8916_DEVICE_openstick-jz02v10=y\n")
        (v.OUT / "version.buildinfo").write_text(self.version["revision"])
        self.system = Path(str(self.prefix) + "-ext4-system.img.gz")
        self.system.write_bytes(gzip.compress(b"test sparse system"))
        external = patch.object(v, "run", self.host_tools)
        external.start()
        self.addCleanup(external.stop)

    def host_tools(self, tool, *args):
        if tool.endswith("/fwtool"):
            return json.dumps({"version": self.version}).encode()
        if tool == "simg2img":
            return b""
        if tool == "debugfs":
            cmd = args[1]
            if cmd == "stats":
                return (b"Block count:    262144\nReserved block count:   512\n"
                        b"Free blocks: 205312\nBlock size: 4096\n")
            if cmd == "cat /usr/lib/opkg/status":
                return "".join(f"Package: {pkg}\nVersion: {ver}\nStatus: install hold installed\n\n"
                               for pkg, ver in self.installed.items()).encode()
            if cmd == "ls -p /lib/modules/6.12.85":
                return "".join(f"/1/100644/0/0/{name}.ko/42/\n" for name in self.modules).encode()
            if cmd == "cat /usr/lib/lua/luci/dispatcher.lua":
                return self.lua
        self.fail((tool, args))

    def prepare(self, boot_override=None):
        def config(values):
            return "".join(f"{key}={value}\n" for key, value in values.items())
        self.tree.write_text(config(self.settings))
        data = config({**self.settings, **(boot_override or {})}).encode()
        kernel = gzip.compress(b"Linux version 6.12.85 test IKCFG_ST" + gzip.compress(data) + b"IKCFG_ED")
        header = b"ANDROID!" + struct.pack("<I24xI", len(kernel), 2048)
        boot = header.ljust(2048, b"\0") + kernel + b"dtb"
        Path(str(self.prefix) + "-ext4-boot.img.gz").write_bytes(gzip.compress(boot))
        self.prefix.with_suffix(".manifest").write_text("".join(f"{k} - {v}\n" for k, v in self.packages.items()))
        sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()} *{p.name}\n"
                       for p in v.OUT.iterdir() if p.is_file() and p.name != "sha256sums")
        (v.OUT / "sha256sums").write_text(sums)

    def test_valid_and_swapped_archive(self):
        self.prepare()
        v.verify()
        for swap in (False, True):
            path = v.OUT / "bundle.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name in ("boot.img", "system.img"):
                    archive.write(v.OUT / "flash_package" / name, name)
            if not swap:
                v.verify_zip(path)
                report = json.loads((v.OUT / v.REPORT).read_text())
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(report["sha256"][path.name], digest)
                self.assertIn(digest, path.with_suffix(".zip.sha256").read_text())
                self.assertTrue(report["embedded_config"])
                self.assertEqual(report["rootfs"], {"capacity_bytes": 1024 << 20, "available_bytes": 800 << 20})
                self.assertEqual(report["compiler_packages"], [])
                self.assertEqual(report["feeds"]["packages"], "a" * 40)
                (v.OUT / "flash_package/system.img").write_bytes(b"wrong")
            else:
                with self.assertRaisesRegex(ValueError, "system.img SHA-256"):
                    v.verify_zip(path)

    def test_disabled_routing_and_embedded_mismatch(self):
        for key in v.ROUTING:
            with self.subTest(key=key):
                self.settings[key] = "n"
                self.prepare()
                with self.assertRaisesRegex(ValueError, key):
                    v.verify()
                shutil.rmtree(v.OUT / "flash_package")
                self.settings[key] = "y"
        self.prepare({"CONFIG_NFT_REDIR": "n"})
        with self.assertRaisesRegex(ValueError, "boot.img CONFIG_NFT_REDIR"):
            v.verify()

    def test_module_required_only_if_modular(self):
        self.modules.remove("nft_redir")
        self.prepare()
        with self.assertRaisesRegex(ValueError, "nft_redir.ko"):
            v.verify()
        shutil.rmtree(v.OUT / "flash_package")
        self.settings["CONFIG_NFT_REDIR"] = "y"
        self.prepare()
        v.verify()

    def test_runtime_and_manifest(self):
        self.installed.pop("python3-ctypes")
        self.prepare()
        with self.assertRaisesRegex(ValueError, "manifest.*python3-ctypes"):
            v.verify()
        shutil.rmtree(v.OUT / "flash_package")
        self.packages.pop("python3-ctypes")
        self.prepare()
        with self.assertRaisesRegex(ValueError, "需要安装 python3-ctypes"):
            v.verify()
        shutil.rmtree(v.OUT / "flash_package")
        self.packages["python3-ctypes"] = self.installed["python3-ctypes"] = "1.0"
        self.lua = b""
        self.prepare()
        with self.assertRaisesRegex(ValueError, "dispatcher.lua"):
            v.verify()

    def test_mixed_revisions_and_bad_digest(self):
        self.prepare()
        self.version["revision"] = "another"
        with self.assertRaisesRegex(ValueError, "boot.img revision"):
            v.verify()
        Path("feeds.lock").write_text("different")
        with self.assertRaisesRegex(ValueError, "feeds.buildinfo"):
            v.verify()
        self.system.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "system.img.gz SHA-256"):
            v.verify()

    def test_resources_use_installed_packages_and_ext4_stats(self):
        with self.assertRaisesRegex(ValueError, "debugfs"):
            v.rootfs_space("Free blocks: 120")
        for name in ("zram-swap", "kmod-zram", "cargo"):
            self.installed[name] = self.packages[name] = "1.0"
        self.prepare()
        v.verify()
        report = json.loads((v.OUT / v.REPORT).read_text())
        self.assertTrue(report["zram_packages"])
        self.assertEqual(report["compiler_packages"], ["cargo"])

    def test_unpinned_git_feed(self):
        Path("feeds.lock").write_text("src-git-full packages https://example.invalid\n")
        shutil.copy("feeds.lock", v.OUT / "feeds.buildinfo")
        self.prepare()
        with self.assertRaisesRegex(ValueError, "packages 缺少完整 Git 提交号"):
            v.verify()

    def test_wrong_arch_or_package_manager(self):
        config = Path(".config").read_text()
        for bad in (config.replace("aarch64_generic", "x86_64"), config.replace("CONFIG_PACKAGE_opkg=y", ""),
                    config + "\nCONFIG_USE_APK=y\n"):
            with self.assertRaisesRegex(ValueError, "aarch64_generic|opkg"):
                v.check_image_target(bad)

    def test_workflow_blocks_failed_checks_and_skips_legacy(self):
        for name in ("organize", "Upload bin directory", "Upload firmware directory",
                     "Generate release tag", "Generate file list", "Upload firmware to release"):
            self.assertIn("steps.verify.outputs.status == 'success'", step(name)["if"])
        self.assertEqual(step("verify")["shell"], "bash")
        for variant in ("-router", ""):
            result = run_step("verify", ".", GITHUB_WORKSPACE=str(ROOT), RUNNER_TEMP=".",
                              JZ02_VARIANT=variant, GITHUB_OUTPUT="out", GITHUB_ENV="env",
                              BYPASS_ROUTER="true" if variant else "false", MAOXIONG_RUNTIME="false")
            if variant:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("sha256sums", Path("jz02-check.log").read_text())
                self.assertFalse(Path("out").exists())
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("status=success", Path("out").read_text())


if __name__ == "__main__":
    unittest.main()
