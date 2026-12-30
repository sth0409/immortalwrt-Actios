"""Verify the JZ02 build tree, Android images and final archive before upload."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

from jz02 import ROUTING, check_image_target, check_python, required_packages

TARGET = "msm89xx/msm8916"
DEVICE = "openstick-jz02v10"
OUT = Path("bin/targets") / TARGET
REPORT = "jz02-verification.json"
# These settings are independent of the legacy iptables targets.
MODULES = {
    "CONFIG_NF_TABLES": "nf_tables", "CONFIG_NF_NAT": "nf_nat",
    "CONFIG_NFT_REDIR": "nft_redir", "CONFIG_NF_TPROXY_IPV4": "nf_tproxy_ipv4",
    "CONFIG_NFT_TPROXY": "nft_tproxy", "CONFIG_NF_SOCKET_IPV4": "nf_socket_ipv4",
    "CONFIG_NFT_SOCKET": "nft_socket",
}


def expect(label, actual, wanted):
    if actual != wanted:
        raise ValueError(f"{label} 期望 {wanted}，实际 {actual}")


def sha256(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def read_outputs():
    prefix = f"immortalwrt-msm89xx-msm8916-{DEVICE}"
    files = [f"{prefix}-ext4-{part}.img.gz" for part in ("boot", "system")]
    manifest = f"{prefix}.manifest"
    sums = dict((name, digest) for digest, name in re.findall(
        r"^([a-f0-9]{64}) [ *](\S+)$", (OUT / "sha256sums").read_text(), re.M))
    verified = {}
    for name in files + [manifest, "version.buildinfo", "config.buildinfo", "feeds.buildinfo"]:
        with (OUT / name).open("rb") as stream:
            digest = sha256(stream)
        expect(name + " SHA-256", digest, sums.get(name, "清单中缺少该文件"))
        verified[name] = digest

    revision = (OUT / "version.buildinfo").read_text().strip()
    source = Path("source.commit").read_text().strip()
    short = re.search(r"-([a-f0-9]{7,40})(?:-dirty)?$", revision)
    if not re.fullmatch(r"[a-f0-9]{40}", source) or not short or not source.startswith(short[1]):
        raise ValueError(f"version.buildinfo 期望源码 {source}，实际 {revision}")
    if f"CONFIG_TARGET_msm89xx_msm8916_DEVICE_{DEVICE}=y" not in (OUT / "config.buildinfo").read_text().splitlines():
        raise ValueError(f"config.buildinfo 缺少目标 {DEVICE}")
    feeds = (OUT / "feeds.buildinfo").read_text()
    if not feeds.strip() or feeds != Path("feeds.lock").read_text():
        raise ValueError("feeds.buildinfo 与本次构建记录 feeds.lock 不一致")
    revisions = {}
    for name, remote in re.findall(r"^src-git(?:-full)?\s+(\S+)\s+(.+)$", feeds, re.M):
        commit = remote.rpartition("^")[2]
        if not re.fullmatch(r"[a-f0-9]{40}", commit) or "^" not in remote:
            raise ValueError(f"feeds.buildinfo 的 {name} 缺少完整 Git 提交号")
        revisions[name] = commit
    packages = dict(line.split(" - ", 1) for line in (OUT / manifest).read_text().splitlines() if line)
    return files, packages, {"source": source, "revision": revision, "feeds": revisions, "sha256": verified}


def run(*args):
    result = subprocess.run(args, capture_output=True, env={**os.environ, "LC_ALL": "C"})
    if result.returncode:
        raise ValueError(f"{args[0]} 执行失败 ({result.returncode}) {result.stderr.decode(errors='replace')[:300]}")
    return result.stdout


def unpack(files, revision, directory):
    directory.mkdir()
    digests = {}
    for name in files:
        image = directory / name.split("-")[-1].removesuffix(".gz")
        with gzip.open(OUT / name, "rb") as src, image.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        meta = json.loads(run("staging_dir/host/bin/fwtool", "-i", "-", image)).get("version", {})
        for key, wanted in (("board", DEVICE), ("target", TARGET), ("revision", revision)):
            expect(f"{image.name} {key}", meta.get(key), wanted)
        with image.open("rb") as stream:
            digests[image.name] = sha256(stream)
    return digests


def boot_config(path, version):
    # msm89xx uses an Android v0 header, a gzip kernel and an appended DTB.
    boot = path.read_bytes()
    if boot[:8] != b"ANDROID!" or len(boot) < 48:
        raise ValueError("boot.img 缺少 Android 启动头")
    size, page = struct.unpack_from("<I24xI", boot, 8)
    kernel = zlib.decompress(boot[page:page + size], 31)
    banner = re.search(rb"Linux version ([^ ]+)", kernel)
    expect("boot.img Linux", banner[1].decode() if banner else None, version)
    start = kernel.find(b"IKCFG_ST\x1f\x8b\x08")
    if start == -1:
        return None
    return zlib.decompress(kernel[start + 8:], 31).decode()


def check_kernel(boot, router, packages, report):
    candidates = list(Path("build_dir").glob("target-*/linux-msm89xx_msm8916/linux-[0-9]*/.config"))
    expect("最终 Linux .config 数量", len(candidates), 1)
    path = candidates[0]
    version = path.parent.name.removeprefix("linux-")
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version):
        raise ValueError(f"无法确认 Linux 版本 {version}")
    expect("清单 kernel 版本", re.split("[~-]", packages.get("kernel", ""))[0], version)
    final = path.read_text()
    embedded = boot_config(boot, version)
    keys = ROUTING | MODULES.keys() | {"CONFIG_NF_NAT_REDIRECT"}

    def settings(config):
        values = dict(re.findall(r"^(CONFIG_\w+)=([ym])$", config, re.M))
        return {k: values.get(k, "n") for k in sorted(keys)}

    selected = settings(final)
    if embedded is not None:
        for key, value in settings(embedded).items():
            expect(f"boot.img {key}", value, selected[key])
    elif "CONFIG_IKCONFIG=y" in final.splitlines():
        raise ValueError("CONFIG_IKCONFIG=y，但 boot.img 无法提取内核配置")
    report.update(kernel=version, config=selected, embedded_config=embedded is not None)
    modules = []
    if router:
        for key in sorted(ROUTING | {"CONFIG_NF_NAT_REDIRECT"}):
            expect(key, selected[key], "y")
        for key, name in MODULES.items():
            if selected[key] == "m":
                modules.append(name + ".ko")
            elif selected[key] != "y":
                raise ValueError(f"{key} 期望 y 或 m，实际 {selected[key]}")
    return modules


def installed_packages(status):
    installed = {}
    aliases = {}
    for record in status.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in record.splitlines() if ": " in line)
        if fields.get("Status", "").endswith(" installed"):
            name = fields["Package"]
            installed[name] = fields["Version"]
            # In opkg the selected libfoo can be installed as libfoo<ABIVersion>.
            abi = fields.get("ABIVersion")
            if abi and name.endswith(abi):
                base = name.removesuffix(abi).rstrip("-")
                if base in fields.get("Provides", "").split(", "):
                    aliases[base] = name
    return installed, aliases


def rootfs_space(stats):
    # Measure the expanded ext4, excluding space reserved for root.
    fields = dict(re.findall(r"^(Block count|Reserved block count|Free blocks|Block size):\s+(\d+)\s*$",
                             stats, re.M))
    if len(fields) != 4:
        raise ValueError("无法从 debugfs 核对 ext4 容量与空闲空间")
    size = int(fields["Block size"])
    available = max(0, int(fields["Free blocks"]) - int(fields["Reserved block count"]))
    return {"capacity_bytes": int(fields["Block count"]) * size, "available_bytes": available * size}


def check_system(image, manifest, required, modules, report):
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        fs = Path(tmp) / "system.ext4"
        run("simg2img", image, fs)

        def read(command):
            return run("debugfs", "-R", command, fs)

        status = read("cat /usr/lib/opkg/status").decode()
        if not status.strip():
            raise ValueError("system.img 缺少可读的 /usr/lib/opkg/status")
        installed, aliases = installed_packages(status)
        for name in sorted(manifest.keys() | installed.keys()):
            expect(f"system.img 与 manifest 的 {name}", installed.get(name), manifest.get(name))
        required = {aliases.get(name, name) for name in required}
        for name in sorted(required):
            if name not in installed:
                raise ValueError(f"system.img 需要安装 {name}，实际缺失")
        if modules:
            listing = read(f"ls -p /lib/modules/{report['kernel']}").decode()
            present = set(re.findall(r"/([^/]+\.ko)(?:\.(?:xz|gz|zst))?/[1-9]\d*/", listing))
            for module in modules:
                if module not in present:
                    raise ValueError(f"system.img 缺少内核模块 {module}")
        if report["maoxiong_runtime"]:
            check_python(status)
            lua = "/usr/lib/lua/luci/dispatcher.lua"
            if not read("cat " + lua).strip():
                raise ValueError(f"system.img 缺少 Lua 调度器 {lua}")
        report["rootfs"] = rootfs_space(read("stats").decode(errors="replace"))
        report["zram_packages"] = {"zram-swap", "kmod-zram"} <= installed.keys()
        report["compiler_packages"] = sorted({"rust", "rustc", "cargo", "llvm", "clang"} & installed.keys())
        report.update(package_count=len(installed), packages={k: installed[k] for k in sorted(required)},
                      modules=modules)


def verify():
    check_image_target(Path(".config").read_text())
    router = os.environ["BYPASS_ROUTER"] == "true"
    runtime = os.environ["MAOXIONG_RUNTIME"] == "true"
    files, packages, report = read_outputs()
    report.update(profile=DEVICE, bypass_router=router, maoxiong_runtime=runtime)
    directory = OUT / "flash_package"
    report["images"] = unpack(files, report["revision"], directory)
    modules = check_kernel(directory / "boot.img", router, packages, report)
    check_system(directory / "system.img", packages, required_packages(router, runtime), modules, report)
    (OUT / REPORT).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"JZ02 V10 Linux {report['kernel']}，镜像与清单一致，共 {len(packages)} 个软件包")


def verify_zip(path):
    report = json.loads((OUT / REPORT).read_text())
    with zipfile.ZipFile(path) as archive:
        for name, digest in report["images"].items():
            expect(f"刷机包 {name} 数量", archive.namelist().count(name), 1)
            with archive.open(name) as stream:
                expect(f"刷机包 {name} SHA-256", sha256(stream), digest)
    with path.open("rb") as stream:
        report["sha256"][path.name] = sha256(stream)
    (path.parent / REPORT).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    path.with_suffix(".zip.sha256").write_text(f"{report['sha256'][path.name]}  {path.name}\n")
    print(f"刷机包 {path.name} SHA-256 {report['sha256'][path.name]}")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 1:
            verify()
        else:
            verify_zip(Path(sys.argv[1]))
    except (OSError, ValueError, EOFError, KeyError, zlib.error, zipfile.BadZipFile) as error:
        sys.exit(f"::error::{error}")
