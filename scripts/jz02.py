"""Apply the optional JZ02 configuration inside the checked-out ImmortalWrt tree."""
from difflib import get_close_matches
import os
from pathlib import Path
import re
import sys

CONFIG = Path(".config")
PLATFORM = Path("target/linux/msm89xx")
ROUTER = {"firewall4", "nftables-json", "ip-full", "kmod-nft-tproxy", "kmod-nft-nat", "kmod-nft-socket"}
ROUTING = {"CONFIG_IP_ADVANCED_ROUTER", "CONFIG_IP_MULTIPLE_TABLES"}
RUNTIME = {
    "luci-base", "luci-lua-runtime", "rpcd", "jsonfilter", "ca-bundle", "ip-full",
    "python3-cryptography", "python3-codecs", "python3-ctypes", "python3-yaml",
    "python3-logging", "python3-urllib", "python3-openssl",
    "kmod-wcn36xx", "wpad-basic-openssl", "iwinfo", "rpcd-mod-iwinfo",
}


def check_target(config):
    required = {
        'CONFIG_TARGET_BOARD="msm89xx"',
        'CONFIG_TARGET_SUBTARGET="msm8916"',
        'CONFIG_TARGET_PROFILE="DEVICE_openstick-jz02v10"',
        'CONFIG_TARGET_msm89xx_msm8916_DEVICE_openstick-jz02v10=y',
    }
    if os.getenv("OPENSTICK_PROFILE") != "jz02v10" or not required.issubset(config.splitlines()):
        raise ValueError("机型与 JZ02 V10 配置不符，停止添加可选组件")


def check_image_target(config):
    check_target(config)
    lines = config.splitlines()
    for expected in ('CONFIG_TARGET_ARCH_PACKAGES="aarch64_generic"', 'CONFIG_PACKAGE_opkg=y'):
        if expected not in lines:
            raise ValueError(f"JZ02 V10 需要 {expected}，当前未选中")
    if "CONFIG_USE_APK=y" in lines:
        raise ValueError("JZ02 V10 需要 opkg，当前选择了 APK")


def required_packages(router, runtime):
    packages = {"opkg"}
    if router:
        packages.update(ROUTER, {"kmod-nf-tproxy"})
    if runtime:
        packages.update(RUNTIME, {"libffi", "python3-cffi", "python3-base"})
    packages.update(os.getenv("JZ02_EXTRA_PACKAGES", "").split())
    return packages


def kernel_config(config):
    # Fail closed if the upstream starts computing the version or adds a subtarget override.
    makefile = (PLATFORM / "Makefile").read_text()
    versions = re.findall(r"^\s*KERNEL_PATCHVER\s*:?=\s*([^\s#]+)", makefile, re.M)
    selected = re.findall(r"^CONFIG_LINUX_(\d+)_(\d+)=y$", config, re.M)
    subtarget = PLATFORM / "msm8916"
    if (len(selected) != 1 or versions != [".".join(selected[0])]
            or re.search(r"^\s*KERNEL_PATCHVER\b", (subtarget / "target.mk").read_text(), re.M)
            or "CONFIG_TESTING_KERNEL=y" in config.splitlines()):
        raise ValueError("内核版本不明确，请核对 msm89xx 的 KERNEL_PATCHVER 和设备配置")
    name = "config-" + versions[0]
    path = PLATFORM / name
    if not path.is_file() or (subtarget / name).exists() or (subtarget / "config-default").exists():
        raise ValueError(f"板级内核配置缺失或存在子目标覆盖，请核对 {path}")
    return path


def enable(path, keys):
    """Keep unrelated lines in order. Replace disabled values and discard duplicate definitions."""
    original = path.read_text()
    lines = []
    pending = set(keys)
    for line in original.splitlines():
        key = line.removeprefix("# ").split(" ", 1)[0].split("=", 1)[0]
        if key not in keys or not (line.startswith(key + "=") or line == f"# {key} is not set"):
            lines.append(line)
        elif key in pending:
            lines.append(key + "=y")
            pending.remove(key)
    lines.extend(key + "=y" for key in sorted(pending))
    updated = "\n".join(lines) + "\n"
    if original != updated:
        path.write_text(updated)


def check_packages(config, required, metadata):
    lines = set(config.splitlines())
    missing = {name for name in required if f"CONFIG_PACKAGE_{name}=y" not in lines}
    if not missing:
        return
    available = set(re.findall(r"^Package: (\S+)$", metadata, re.M))
    errors = []
    for name in sorted(missing):
        if name in available:
            reason = "已定义但未选入镜像，请检查依赖冲突或目标限制"
        elif similar := get_close_matches(name, available, n=2, cutoff=0.85):
            reason = "找不到原包名，请核对是否改名，近似包 " + ", ".join(similar)
        else:
            reason = "软件源中缺少该包，请核对源码与 feed 版本"
        errors.append(f"{name} 需要 =y，{reason}")
    raise ValueError("\n::error::".join(errors))


def check_python(metadata):
    # Use the resolved interpreter package, including when the feed layout is custom.
    versions = re.findall(r"^Package: python3-base\n(?:(?!Package:)[^\n]+\n)*?Version: (\d+)\.(\d+)\b",
                          metadata, re.M)
    if len(versions) != 1:
        raise ValueError("无法确认 python3-base 的版本，请核对软件包元数据")
    if tuple(map(int, versions[0])) < (3, 10):
        raise ValueError("猫熊运行依赖需要 Python 3.10 及以上")


def check_sources(config):
    feeds = Path("files/etc/opkg/distfeeds.conf")
    if not feeds.is_file():
        return
    urls = re.findall(r"^src(?:/gz)?\s+\S+\s+(\S+)", feeds.read_text(), re.M)
    if any("/targets/" in url and "/targets/msm89xx/msm8916/" not in url for url in urls):
        print("::warning::内核源与 msm89xx/msm8916 目标不符，请使用同次构建的模块，勿强装其他目标的 kmod")
    releases = set(re.findall(r"/releases/([^/]+)/packages/", "\n".join(urls)))
    version = re.search(r'^CONFIG_VERSION_NUMBER="([^"]+)"$', config, re.M)
    if releases and (not version or releases != {version[1]}):
        print("::warning::用户态软件源的发行版本与本次构建未确认一致，请核对 distfeeds.conf")


def main():
    config = CONFIG.read_text()
    router = os.getenv("BYPASS_ROUTER") == "true"
    runtime = os.getenv("MAOXIONG_RUNTIME") == "true"
    if sys.argv[1:] == ["check"]:
        check_image_target(config)
        packages = required_packages(router, runtime)
        metadata = Path("tmp/.packageinfo").read_text()
        check_sources(config)
        check_packages(config, packages, metadata)
        if runtime:
            check_python(metadata)
        print(f"JZ02 V10 已核对 {len(packages)} 个选定包及关键依赖")
        return
    check_target(config)
    packages = (ROUTER if router else set()) | (RUNTIME if runtime else set())
    if len(sys.argv) == 3 and sys.argv[1] == "extras":
        extras = sys.argv[2].split()
        if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", name) for name in extras):
            raise ValueError("额外包名格式不正确，请使用空格或逗号分隔")
        packages.update(extras)
    elif len(sys.argv) != 1:
        raise ValueError("未知的 JZ02 构建步骤")
    elif router:
        path = kernel_config(config)
        enable(path, ROUTING)
        print(f"JZ02 V10 已设置 IPv4 策略路由和 fw4 组件，板级配置 {path}")
    enable(CONFIG, {"CONFIG_PACKAGE_" + name for name in packages})


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"::error::{error}")
