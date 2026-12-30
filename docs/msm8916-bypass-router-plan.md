# MSM8916 旁路由适配计划 · 首台设备 JZ02 V10

**第 1 至 5 阶段已在本地实现**。已验证构建配置、镜像检查流程和网页模拟请求。尚未运行 GitHub Actions 或编译本分支完整固件，最终镜像清单、体积、内核与真机安装仍待验证。

目标是让 JZ02 V10 通过 Wi-Fi 连接主路由，USB 只供电。手机仍连主路由的 Wi-Fi，只有手动指定网关和 DNS 的设备使用旁路由。固件提供 IPv4 透明代理能力，可选预装猫熊运行依赖。猫熊 `0.9.0-36` 通用 IPK 单独安装，后续升级插件无需重刷固件。

## 先选构建方式

两个独立选项均默认关闭。首轮只为 `jz02v10` 开放。其他板型继续使用现有构建路径，逐款验收后再扩大范围。

| 旁路由增强支持 | 预装猫熊运行依赖 | 生成内容与适用场景 |
|---|---|---|
| 关 | 关 | 保留原始构建行为，作为回归对照 |
| 开 | 关 | 编入 IPv4 策略路由及 fw4 透明代理组件，供需要这些能力的插件使用 |
| 关 | 开 | 只增加运行库，适用于已有策略路由能力的自定义内核。页面提示仍需核对接管能力 |
| 开 | 开 | **JZ02 V10 推荐组合**。刷机后可单独安装通用 IPK，仍需配置并确认可信网络入口 |

两个选项均不安装代理客户端，不写入账号、订阅、Wi-Fi 密码或固定家庭网段。保留现有 `extra_packages`、上游版本选择、管理 IP 和主机名设置。用户自行勾选其他代理时，运行时只能由一套服务接管流量。

## 为什么需要改固件

复查基线为 [本仓库 `89e77bc`](https://github.com/sth0409/immortalwrt-Actios/tree/89e77bc84e0cb4a15fd11c8fb14f91aba808b814)，[锁定的上游](../upstream_lock.txt) 为 `lkiuyu/immortalwrt@7fe583d9`。当时本 fork 尚无 JZ02 构建产物。以下三种证据应分别记录。

| 证据 | 已确认的事实 | 对适配的影响 |
|---|---|---|
| [JZ02 配置](../config/jz02v10.config) | 选择了 `aarch64_generic`、opkg、fw4、`nftables-json`、`ip-full`、`kmod-nft-nat` 和 `rpcd-mod-iwinfo`。未显式选中 nft TProxy、socket、LuCI Lua 和所需 Python 组件 | 通用 IPK 的包架构匹配。最终依赖要查构建后的清单 |
| [上游板级内核配置](https://github.com/lkiuyu/immortalwrt/blob/7fe583d96eabe34efdc2f764a6f413a56e687eca/target/linux/msm89xx/config-6.12#L404) 与 [原版 DIY 脚本](https://github.com/sth0409/immortalwrt-Actios/blob/89e77bc84e0cb4a15fd11c8fb14f91aba808b814/diy-part2.sh#L16-L21) | 板级配置明确关闭 IPv4 高级路由。原版修复段已注释，按名称搜索还会把关闭行当作已启用 | 要修改实际参与构建的内核配置，并校验最终值 |
| [上游 JZ02 成品 2026.05.31-2335](https://github.com/x7780/immortalwrt-Actios/releases/tag/2026.05.31-2335-jz02v10) | 软件包清单已有 nft TProxy、socket 和 NAT。实读 `boot.img` 的 Linux 6.12.85 配置仍为 `# CONFIG_IP_ADVANCED_ROUTER is not set`，未生成 `CONFIG_IP_MULTIPLE_TABLES=y` | 模块存在仍可能无法接管。此镜像只作对照，不能代替本分支的新构建结果 |

猫熊完整 TProxy 和混合模式都用 UDP TProxy，需要用 IPv4 策略路由把标记流量送回本机表 `20260`。IPv6 多表、IPv4 组播多表和 `ip-full` 都不能补齐缺少的 IPv4 单播策略路由。参见 [Linux 6.12 IPv4 配置依赖](https://github.com/torvalds/linux/blob/v6.12/net/ipv4/Kconfig#L56-L58) 和 [内核 TProxy 文档](https://docs.kernel.org/networking/tproxy.html)。

## 分阶段实施

每阶段单独测试、单独提交。第 1 阶段先确定开关和默认行为，第 2、3 阶段可分别准备。第 4 阶段汇合检查构建产物，第 5 阶段接入网页，第 6 阶段再做真机验收。未取得真机前，可完成前五阶段，发布说明须保留真机待验状态。

### 第 1 阶段 · 保留原有构建路径

本阶段涉及 [高通 410 编译工作流](../.github/workflows/Build_高通410%20imm.yml) 的输入和构建摘要。

- 增加两个布尔输入，命名为 `bypass_router` 和 `maoxiong_runtime`。缺省、布尔假和字符串 `false` 都按关闭处理。旧网页、手动触发和旧调用方省略参数时沿用原行为。
- 只在选择 `jz02v10` 且开启对应选项时注入增量配置。其他机型显式请求未支持的选项时提前说明原因。保留默认机型，不把 JZ02 的依赖写入其他板型。
- 记录机型、开关、实际检出的源码提交和各 feed 版本。先保留一份两个选项均关闭的基线构建，后续对照时固定相同的源码和 feed 版本。分支试编译只上传测试产物，避免触发正式 Release 或改写上游锁文件。

**验收时**覆盖四种组合、旧请求缺参和非目标机型。对照构建检查目标设备、包清单和内核关键项，排除日期等无关差异。构建摘要与实际生效的开关一致。

**复用对照版本**。保留双关闭组合原始结果和 `build-config` 产物。正式做四组对照前，先核对 `feeds.lock` 中的 `packages` 与源码兼容。对上文的 `7fe583d9`，如双关闭锁中缺少 `libffi`，先按第 3 阶段更正锁中的 `packages` 提交，或采用开启运行依赖构建生成的兼容锁。把该锁放在测试分支根目录，`custom_hash` 填入 `source.commit` 的完整提交号。使用同一份锁重新跑双关闭基线和另外三组，逐项核对摘要中的提交。其他机型忽略该锁。只有默认分支执行发布和历史运行清理。

### 第 2 阶段 · 补齐 IPv4 策略路由和 fw4 能力

[diy-part2.sh](../diy-part2.sh) 在载入机型配置后调用 [JZ02 配置脚本](../scripts/jz02.py)。未开启选项时保持原有行为。

1. 在本次构建检出的源码中，依据实际目标和内核版本定位板级配置。当前路径为 `target/linux/msm89xx/config-6.12`。遇到路径缺失、版本不明确时停止增强构建，避免批量改写所有 `config-*`。
2. 将 `CONFIG_IP_ADVANCED_ROUTER` 和 `CONFIG_IP_MULTIPLE_TABLES` 各归一为唯一的 `=y`。已有关闭注释或其他值时替换，缺项时补入，已启用时保持。仅在顶层配置追加未经定义的 `CONFIG_KERNEL_*` 项无法保证生效。
3. 在 `make defconfig` 前合并所需软件包。保留 `firewall4`、`nftables-json` 和 `ip-full`，明确选择 `kmod-nft-tproxy`、`kmod-nft-nat`，一并提供 `kmod-nft-socket` 供需要 socket 匹配的规则使用。核对自动选入的 `kmod-nf-tproxy` 等依赖。沿用 fw4，保留系统已有规则。

**验收时**用缺项、关闭注释、已开启和重复定义四组样本各执行两次，检查结果一致。两个选项均关闭时，保留原内核设置。增强组合进入第 4 阶段核实真正编进镜像的值。

**本地验证**。使用上文锁定的上游源码，在隔离 ARM64 Linux 环境运行了真实的 `make defconfig`。增强关闭时，结果与同源基线逐字节一致。开启后，`scripts/kconfig.pl` 合并通用和板级配置得到两项 IPv4 设置均为 `y`，`kmod-nf-tproxy` 随 nft TProxy 自动选入。这里验证的是构建配置，最终 Linux 内核和刷机包留待第 4 阶段验证。

### 第 3 阶段 · 可选预装猫熊运行依赖

本阶段涉及目标软件包选择和软件源核对。以 `0.9.0-36` 通用 IPK 的控制文件、安装前检查和 Wi-Fi 入口检查为基线。

| 用途 | 构建时核对的组件 |
|---|---|
| LuCI 与管理接口 | `luci-base`、`luci-lua-runtime`、`rpcd`、`jsonfilter`、`ca-bundle`、`ip-full` |
| Python 3.10 及以上 | `python3-cryptography`、`python3-codecs`、`python3-ctypes`、`python3-yaml`、`python3-logging`、`python3-urllib`、`python3-openssl` |
| 无线接入与检测 | 保留 `kmod-wcn36xx`、`wpad-basic-openssl`、`iwinfo`、`rpcd-mod-iwinfo` 及其依赖 |

- 将所选组件与用户额外包合并去重。核对 `make defconfig` 是否移除了某个选项，区分缺少包、包名变化和依赖冲突。无需把整个 Python 包集、猫熊 IPK 或 Mihomo 写入固件。
- 当前 [distfeeds.conf](../files/etc/opkg/distfeeds.conf) 的内核包源指向 `24.10-SNAPSHOT/targets/armsr/armv8`。增强固件优先采用同一次 MSM8916 构建的内核模块，禁止靠强装其他目标或不同 ABI 的模块通过验收。另核对用户态软件源与实际构建版本是否匹配。

**软件源选择**。实测 `7fe583d9` 搭配 `immortalwrt/packages@2ae29a3b` 时，即便 `make defconfig` 成功，Python 依赖的 `libffi` 仍会缺失。仅在 JZ02 V10 开启猫熊运行依赖、源码为该完整提交且沿用默认软件源时，将 `packages` 固定到[上游 JZ02 发布产物](https://github.com/x7780/immortalwrt-Actios/releases/tag/2026.05.31-2335-jz02v10)的 `feeds.buildinfo` 所用版本 `95d9b913a278057ee0f1e5d10fa768d237075a40`。仓库根目录的 `feeds.lock` 优先，其次是自定义 `feeds.conf.default`，两者均不自动改写。未指定锁时其余源沿用原有策略。

**配置核对**。启用任一选项时，`make defconfig` 后同时核对预设与额外选包。启用运行依赖时，从 `tmp/.packageinfo` 核对 `python3-base` 版本，缺包、未选入镜像、版本低于 3.10 或无法确定版本均停止构建。现有 `distfeeds.conf` 中的内核源与目标不符，用户态源 `24.10-SNAPSHOT` 与当前构建也未确认一致。工作流分别告警，不自动改源，不强装模块。

**本地测试**。依赖 Python 3.9 以上和 PyYAML，在仓库根目录运行 `python3 scripts/test_jz02.py -v`。另在 ARM64 Linux 临时环境，使用相同上游源码、同一组离线软件源和兼容的 `packages` 版本执行四次 `make defconfig`。第三方 `smpackage` 仅取配置所需的包元数据。下表按 `CONFIG_PACKAGE_*=y` 配置行计数，最终包数以镜像清单为准。

| 旁路由增强 | 猫熊运行依赖 | 选中配置行 | 相对双关闭 |
|---|---|---:|---:|
| 关 | 关 | 319 | 与原版配置逐字节一致 |
| 开 | 关 | 323 | 增加 4 项 TProxy 与 socket 内核模块 |
| 关 | 开 | 336 | 增加 17 项 Python、Lua 和相关库 |
| 开 | 开 | 340 | 增加 21 项，25 个预设包和关键依赖全部选中 |

本地核对了通用 IPK 控制文件中的 12 项直接依赖和 Lua 调度器源码。额外添加 `htop`、重复选包、自定义管理 IP 和主机名均通过验证。构建摘要会列出解压后的 `boot.img`、`system.img` 和刷机 ZIP 的字节数及各 `.manifest` 的记录数，完整清单随固件产物保留。

**验收时**比较有无运行依赖两组镜像的包清单和体积。同时开启两个选项的镜像应能在不临时下载额外依赖的条件下安装单独提供的 IPK。本阶段核对依赖和文件，安装前后空间、Python 模块导入、Lua 调度器和 RPC 注册情况在第 6 阶段实测。

**Rust 构建兼容性**。首次双开构建在 `rust/host` 下载临时 LLVM 包时返回 404。只有 JZ02 开启运行依赖、`packages` 提交为上述 `95d9b913` 且 Rust 配方哈希匹配时，工作流才替换主机编译步骤。[构建规则](../scripts/jz02-rust.mk) 使用 [Rust 1.94.0 官方发行清单](https://static.rust-lang.org/dist/2026-03-05/channel-rust-1.94.0.toml) 中的四个组件，逐个校验 SHA-256 并在编译机上试链接 ARM64 musl 动态库。工具链不随固件安装。

同一构建还校验 `python-cryptography` 配方，给锁定的 `46.0.7` 应用[上游交叉编译修复](https://github.com/immortalwrt/packages/commit/903d8a3d07c2790548b54585dc7b507ac42064e2)。Rust 的 CFFI 构建脚本按 `PYO3_CROSS_LIB_DIR` 定位目标 Python 头文件，避免误用 Ubuntu 同版本头文件。补丁随仓库保存，不增加设备端软件包。后续更新软件源时，若已包含该修复，应移除本地补丁。

### 第 4 阶段 · 校验镜像并拦截失败的发布

工作流用 `OPENSTICK_PROFILE` 选择配置文件，避免覆盖 ImmortalWrt 的 Make 变量 `PROFILE`。后者从 `CONFIG_TARGET_PROFILE` 读取 `DEVICE_openstick-jz02v10`，生成与镜像同前缀的 `openstick-jz02v10.manifest` 清单。校验前会记录实际产物文件名。

| 检查点 | 通过条件 |
|---|---|
| `make defconfig` 后 | 机型为 `openstick-jz02v10`，架构为 `aarch64_generic`，选择 opkg，对应开关所需包均已选入 |
| 内核编译后 | 增强开启时，实际 Linux 构建目录的最终 `.config` 中两项 IPv4 开关均为 `y`。核对 TProxy 和 REDIRECT 支持，编为模块时检查镜像确实包含相应模块 |
| 镜像生成后 | 核对同一构建的 `boot.img`、`system.img`、`.manifest` 和构建信息。可提取内核配置时与最终 `.config` 交叉核对。运行依赖开启时逐项检查包和 Lua 调度器 |
| 上传前 | 保存开关组合、上游与 feed 提交、内核版本、关键配置、依赖核对结果和最终刷机包 SHA-256。不同组合不能覆盖彼此的产物 |

任一选项启用后，[校验脚本](../scripts/verify_jz02.py) 核对 JZ02 的 ext4 镜像、构建信息和清单的 SHA-256，通过本次构建的 `fwtool` 比对两份镜像内的机型和版本。借助 `simg2img` 和只读 `debugfs` 逐项对照镜像内 opkg 记录与清单。打包只使用验证过的镜像，生成 ZIP 后再校验其中两个文件的内容。两个选项都关闭时，沿用原有打包流程，跳过增强检查。

校验失败时不上传固件或发布 Release。诊断文件保存在 `jz02-diagnostics` 测试产物中。成功时随 ZIP 保存 `jz02-verification.json` 与 `.zip.sha256`，启用选项的产物名和发布标签分别追加 `-router`、`-runtime` 或 `-router-runtime`，便于四组对照。[定时更新 hash 工作流](../.github/workflows/定时更新hash.yml) 使用其他机型验证，不能作为 JZ02 已通过的证明。

**验收时**模拟关闭任一策略路由开关、缺少必需模块、缺失运行库、镜像与清单不匹配。每种失败均应阻止发布。两个选项均关闭时，普通构建不因增强要求失败，正常增强构建能产生可追溯的测试包。

**本地复查**。在仓库根目录运行 `python3 -m unittest discover -s scripts -p 'test_*jz02.py'`。模拟测试覆盖关闭策略路由、缺失模块、缺失运行库与 Lua 文件、包版本和清单不符、混用不同版本、打包后镜像被替换等情况。另使用上文的上游 JZ02 旧刷机包，只读核对了 306 条 opkg 记录和 7 个相关模块。其 `boot.img` 关闭了高级路由，`system.img` 缺少 `luci-lua-runtime`，分别触发对应拦截。原包仅提供解压后的两份镜像，本地重新压缩后生成了测试用校验清单。该测试不代表本分支已完成完整固件编译。

### 第 5 阶段 · 网页与手动编译保持一致

本阶段涉及 [网页入口](index.html)、[构建参数](app.js)、必要的 [样式](style.css) 和后续 [使用说明](../README.md)。

- 在系统设置中展示两个开关及中英文说明。构建摘要写清增强能力、运行依赖和仍需另装 IPK。切换到其他机型时清除不适用的选项。
- 使用与 Actions 相同的独立输入，保留现有自定义包和系统设置。旧工作流不支持新参数时给出明确提示，避免悄悄提交普通构建。
- 网页从验证过的仓库信息读取默认分支，显示在构建摘要中。每次点击只向该分支发送一次请求。HTTP 422 不切换分支、不移除参数重发。开发分支先用模拟请求核对参数，后续试编译请在 Actions 明确选择测试分支。

**验收时**覆盖桌面和手机视图、语言切换、四种组合、换机型与旧工作流。比对相同选择下网页和 Actions 的输入及构建摘要。页面与工作流兼容后再部署。

**本地验证**。在可加载 `playwright-core` 的 Node.js 环境中执行 `node scripts/test_jz02_web.cjs`。可以用 `CHROMIUM_PATH` 指向本机浏览器。测试拦截所有网络请求，使用本地文件与模拟的 GitHub 响应，覆盖 1280、390、320 像素视图、中英文切换、四种输入组合、跨机型重置、旧工作流 422、双开成功提交与普通机型提交。开发分支未部署 Pages，也未向 GitHub 发送真实编译请求。

### 第 6 阶段 · JZ02 V10 真机验收和回退

**先核对资源**。保留原机型的 1024 MiB ext4 配置和 zram 组件。用 `jz02-verification.json` 的 `rootfs.available_bytes` 核对展开后的空闲容量，已扣除保留块。通用 IPK `0.9.0-36` 的安装文件合计约 71 MiB，另需预留配置、数据库更新与升级空间。刷机前核对实际分区大小，启动后用 `df -h / /tmp` 核对可用空间。若 `/tmp` 在内存中，上传安装包也会暂占内存。分别在空载、连接和同步时记录 `/proc/meminfo` 的 `MemAvailable`、`/proc/swaps` 和内核日志中的 OOM 记录。报告中的 `zram_packages` 只表示包含相关软件包，实际启用状态和可承载的连接量需真机验证。

先用一台手机试验，主路由继续管理 DHCP。JZ02 以 Wi-Fi 客户端模式接入，USB 只供电。

```text
主路由 Wi-Fi
├── JZ02 V10（STA，固定私网地址，默认网关为主路由）
├── 测试手机（IPv4 网关和 DNS 指向 JZ02）
└── 对照设备（继续使用主路由分配的配置）
```

| 顺序 | 操作与通过条件 |
|---|---|
| 1. 准备恢复手段 | 备份原配置和可用镜像，核对设备型号、分区及校验值。记录测试手机原网关、DNS 和恢复方式，确认无线失联后仍能救援 |
| 2. 确认网络 | 选择直接绑定 STA 的逻辑接口，例如 `wwan`。固定一个与主路由同网段且未占用的私网地址，避免其他接口网段重叠。唯一优先默认路由指向主路由，客户端之间可互访 |
| 3. 确认转发 | 开启 IPv4 转发，仅允许可信入口所需的入站和转发。避免向主网提供第二套 DHCP 或 RA。关闭流量分载及冲突代理，检查入口 IPv6、客户端移动数据、VPN 和私人 DNS 对测试的影响 |
| 4. 安装与连接 | 核对 `opkg print-architecture`、活动 fw4、IPv4 多表路由和空间。安装通用 IPK，确认 `ubus list luci.maoxiong` 有结果。在「诊断工具 → 旁路由网络入口」核对并信任无线入口，再连接 |
| 5. 单机测试 | 把测试手机的 IPv4 网关与 DNS 一起指向 JZ02。停机切换完整 TProxy 与混合模式，分别验证代理与直连出口、TCP、UDP、DNS 命中计数和策略路由表 `20260`。另一台沿用主路由的设备应不受影响 |
| 6. 恢复与稳定性 | 验证同一接入点掉线重连、接入点或网关变化后暂停接管、开机恢复、连续运行以及独立升级 IPK。停止后确认插件规则和策略路由已清理，系统防火墙原有规则保留 |

**回退时**先把测试手机的网关与 DNS 一起恢复到原值或 DHCP，确认主路由可用。再停止插件并检查清理结果。仅在固件本身出现问题时，按已验证的救援方式恢复对应型号的原镜像和配置。

**交付记录中**分别标注「构建通过」「IPK 安装通过」「无线转发通过」「恢复测试通过」，附固件版本、插件版本、接管模式、测试时长与未通过项。记录不包含无线凭证、订阅链接、账号或令牌。其他 MSM8916 设备沿用同一验收表，逐款确认。
