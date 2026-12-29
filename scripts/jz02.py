"""Apply the optional JZ02 configuration inside the checked-out ImmortalWrt tree."""
import os
from pathlib import Path
import re
import sys

CONFIG = Path(".config")
PLATFORM = Path("target/linux/msm89xx")
ROUTER = {"firewall4", "nftables-json", "ip-full", "kmod-nft-tproxy", "kmod-nft-nat", "kmod-nft-socket"}
ROUTING = {"CONFIG_IP_ADVANCED_ROUTER", "CONFIG_IP_MULTIPLE_TABLES"}


def check_target(config):
    required = {
        'CONFIG_TARGET_BOARD="msm89xx"',
        'CONFIG_TARGET_SUBTARGET="msm8916"',
        'CONFIG_TARGET_PROFILE="DEVICE_openstick-jz02v10"',
        'CONFIG_TARGET_msm89xx_msm8916_DEVICE_openstick-jz02v10=y',
    }
    if os.getenv("PROFILE") != "jz02v10" or not required.issubset(config.splitlines()):
        raise ValueError("机型与 JZ02 V10 配置不符，停止添加可选组件")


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


def prepare():
    config = CONFIG.read_text()
    check_target(config)
    if os.getenv("BYPASS_ROUTER") == "true":
        path = kernel_config(config)
        enable(path, ROUTING)
        enable(CONFIG, {"CONFIG_PACKAGE_" + name for name in ROUTER})
        print(f"JZ02 V10 已设置 IPv4 策略路由和 fw4 组件，板级配置 {path}")


if __name__ == "__main__":
    try:
        prepare()
    except (OSError, ValueError) as error:
        sys.exit(f"::error::{error}")
