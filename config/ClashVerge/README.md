# Mihomo 全局覆写与静态 IP 链式代理配置说明

本目录维护适用于 **Clash Verge**、**FlClash** 及 Mihomo（v1.18+）专属客户端的全局预处理脚本、离线 MRS 规则构建流水线、Cloudflare Worker 隐私注入组件及静态 IP 链式测速工具（当前对应 `Scripts.js` v4.0.0、`bench_static_chain.py` v0.6、`worker.js`、`build_mrs_rules.py`）。

## 目录结构与生效优先级

| 文件 / 目录 | 作用 | 隐私边界 |
| :--- | :--- | :--- |
| [`Scripts.js`](./Scripts.js) | 全局预处理：节点打标、按需探活、静态 IP 链式构建、MRS 两阶段分流与防泄露 DNS | 公开安全，无凭据 |
| [`Merge.yaml`](./Merge.yaml) | Clash Verge 全局扩展覆写模板：静态 IP 凭据、前置节点池与多窗口端口 | 仅作模板，本地填值勿提交 |
| [`worker.js`](./worker.js) | Cloudflare Worker 注入脚本：鉴权、边缘缓存公开脚本并动态注入私密配置 | 公开安全，凭据存 KV |
| [`worker_private_config.json`](./worker_private_config.json) | Cloudflare KV / 环境变量用的私密配置 JSON 模板 | 仅作模板，真实值存后台 |
| [`build_mrs_rules.py`](./build_mrs_rules.py) | 离线规则编译器：合并去重 27 份源规则、编译 `.mrs` 并做等价回归校验 | 公开安全 |
| `.github/workflows/build-mrs.yml` | 位于仓库根目录：定时与提交触发 MRS 构建，产物自动发布至 `mrs-rules` 分支 | 公开安全 |
| [`bench_static_chain.py`](./bench_static_chain.py) | 静态 IP 链式测速工具：前置粗筛、跨 IP 并行、分层采样与双层隔离 | 公开安全（凭据存本地配置） |
| [`setup_bench_task.ps1`](./setup_bench_task.ps1) | Windows 定时测速任务注册与卸载脚本，默认锁定主客户端与主聚合订阅 | 公开安全 |
| `results/` | 本地运行目录：历史数据库、推荐导出、日志、全局锁、`bench_config.local.json` 及隔离区 | 仅存本地，须加入 `.gitignore` |

配置执行顺序为 `原始订阅 -> Merge.yaml -> Scripts.js`，同一参数按以下优先级覆盖：

```text
Merge.yaml 对应字段 > 旧版 static-proxy > REMOTE_STATIC_CONFIG（Worker 动态注入）> STATIC_CONFIG（脚本默认）
```

`Merge.yaml` 中的自定义临时字段在 `Scripts.js` 读取后会自动从最终配置中清除，不会触发 Mihomo 未知字段警告。

---

## 离线 MRS 规则构建（GitHub Actions）

所有客户端统一消费预编译二进制规则树（`.mrs`），终端不再重复解析数万行文本规则。

### 工作机制
1. **统一编译源**：`.github/workflows/build-mrs.yml` 每日 `04:15 UTC`（北京时间 `12:15`）定时运行，且在 `main` 分支修改 `Rules/**`、`build_mrs_rules.py` 或工作流本身时自动触发。仓库内的自建规则（`Rules/Policies/*`、`Rules/RuleSets/*`）直接读取本地检出文件，外部源拉取失败时自动回退上次缓存。
2. **无损拆分与去重**：`build_mrs_rules.py` 严格按原始五阶段优先级将 27 份源规则拆分为三类产物并发布至独立的 `mrs-rules` 分支：
   - `domain/*.mrs`：18 个有序业务域名树 + 1 个纯海外代理 QUIC 拦截树（`overseas_quic.mrs`）。
   - `ip/*.mrs`：10 个跨阶段精确差集、两两互斥的 IP-CIDR 前缀树 + 1 个国内 IP 树（`cn.mrs`）。
   - `classical/*.list`：18 个极简零 DNS 残余列表（仅保留 `DOMAIN-KEYWORD`、`PROCESS-NAME` 及强制 `no-resolve` 的辅助项）。
3. **发布前回归校验**：脚本在编译前会用全量域名、IP 边界点、关键词与进程名向量对比「原 27 规则集顺序」与「编译后流水线」，仅当路由差异 `Diff = 0` 且产物有变更时才推送到 `mrs-rules` 分支。

### 首次仓库配置与运维提示
- **工作流写权限**：在 GitHub 仓库 `Settings -> Actions -> General -> Workflow permissions` 中开启 **Read and write permissions**，允许自动推送 `mrs-rules` 分支。工作流不依赖第三方外部 Action，可直接保留最严格的仅限本人仓库 Action 策略。
- **上线顺序**：新部署仓库时，须先在 GitHub `Actions` 页面手动执行一次 `Build Mihomo MRS Rules` 并确认 `mrs-rules` 分支已生成，再在客户端启用 `Scripts.js` v4.0.0。
- **60 天定时保活**：公开仓库若连续 60 天无默认分支提交，GitHub 会自动暂停 `schedule` 定时任务，收到提示后在 `Actions` 页面点击 `Enable workflow` 即可恢复。
- **内核版本要求**：各端 Mihomo 内核需为 **v1.18 及以上**。

---

## 多端部署指南

### 1. Clash Verge（桌面端推荐）
1. 在「全局扩展脚本」中导入或粘贴 `Scripts.js`：`https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ClashVerge/Scripts.js`
2. 复制 [`Merge.yaml`](./Merge.yaml) 模板内容到客户端「全局扩展覆写（Merge）」，按需填写静态 IP `endpoint`、前置 `nodes` 列表与 `window-listeners` 端口。
3. 刷新订阅即可生效；后续更新公开 `Scripts.js` 不会覆盖本地 `Merge.yaml` 中的隐私配置。

### 2. FlClash / Mihomo 专属客户端（远程注入 + 边缘缓存）
支持 URL 导入脚本的客户端会自动远程拉取，使用 [`worker.js`](./worker.js) 配合 **Cloudflare Workers KV** 实现云端动态拼装与隐私隔离：

1. **存放私密配置（Workers KV）**
   - 在 Cloudflare 创建 KV 命名空间，新建键 `PRIVATE_CONFIG`。
   - 复制 [`worker_private_config.json`](./worker_private_config.json) 模板，填入真实静态 IP 凭据与 `nodes` 列表后存入该键（兼容驼峰与 `Merge.yaml` 短横线键名）。
2. **部署 Worker 并配置绑定与变量**
   - 新建 Cloudflare Worker，粘贴 [`worker.js`](./worker.js) 完整代码并部署。
   - **KV 绑定**：变量名 `CONFIG_KV`，绑定上述命名空间（未绑定时自动回退读取同名环境变量 `PRIVATE_CONFIG`）。
   - **环境变量**：`ACCESS_TOKEN`（Secret，32 位以上纯字母数字访问密钥）、`GITHUB_RAW_URL`（Text，指向本仓库 `Scripts.js` Raw 直链）。
3. **导入客户端与缓存机制**
   - 在客户端通过 URL 导入：`https://<Worker域名>/script.js?token=<ACCESS_TOKEN>`。
   - **边缘缓存边界**：Worker 仅在边缘缓存不含凭据的**公开 `Scripts.js`**（绑定自定义域名时启用 `caches.default`，60 秒内直接命中返回 `X-Upstream-Cache: HIT`，超时后边返回旧缓存 `STALE` 边在后台按 `ETag` 异步回源；默认 `*.workers.dev` 自动回源）。注入私密配置后的最终响应始终锁死 `Cache-Control: no-store, private`，不会被 CDN 缓存。
   - **立即拉取最新脚本**：向 GitHub 推送新版 `Scripts.js` 后若不想等待缓存刷新，在链接末尾追加 `&refresh=1` 访问一次即可强制穿透回源更新边缘缓存。
   - **换客户端与端口边界**：专属客户端的外部控制端口由客户端自身托管，换端时 Worker 无需改动，仅按需调整本地 `results/bench_config.local.json` 中的 `CLIENTS`。
4. **安全与控制台快捷入口**
   - 等同于明文凭据的是**带 `token` 的完整 Worker 链接**及**客户端本地落盘脚本**，切勿外发或截图。若疑泄露，更换 `ACCESS_TOKEN` 并重新部署，旧链接立即返回 `404`。
   - 修改私密配置：`存储和数据库` -> `Workers KV` -> 选择命名空间 -> `KV 对` -> 编辑 `PRIVATE_CONFIG`（KV 全球同步最长约 60 秒）。
   - 修改脚本地址或密钥：`计算` -> `Workers 和 Pages` -> 进入对应 Worker -> `设置`。

---

## 核心配置项说明

### 1. 静态 IP 配置（`static-proxies` / `staticProxies`）
- **自动建组与探针**：每条有效配置自动生成独立手动选择组 `🏠 静态 · <name>`、独享隐藏前置选择器 `🧪 测速前置|<storageKey>` 与隐藏测速探针 `🧪 静态测速探针|<name>|<storageKey>`。
- **`endpoint`**：支持 `ip:port`、`ip:port:user:pass`、`[IPv6]:port:user:pass` 及 `socks5/http(s)://` URI 简写；`endpoint` 与 `server` 均留空则自动跳过。除简写外完整继承任意 Mihomo 标准协议字段（`tls`、`sni`、`uuid` 等）。
- **`nodes`**：填入测速筛选后的机场前置节点列表。脚本按原序逐项匹配（单条优先精确命中，未命中时再按 `current-airport` / 订阅名做去前缀回退），最终截取当前订阅存活的前 `max-static-nodes`（默认 `15`）个生成链式节点。
- **`region`**：前置地区/国家回退与兜底。支持国家 ISO 代码（如 `JP`、`HK`、`SG`、`CA`）、地区组缩写（`US` / `HKTW` / `JPKRSG` / `EU` / `LOW` / `OTHER`）及旧版数字 `1–6`，多选用逗号分隔：
  - **命中 `nodes` 时**：仅在底部挂载对应地区策略组作为应急兜底链路（如 `🔗 日本 · 🌏 日韩新`）。
  - **`nodes` 为空或对当前订阅 0 命中时**：按粒度展开前置单节点链路（国家缩写仅展开该国国旗节点，地区组缩写展开整组），受 `max-region-fallback-nodes` 控制（默认 `25`；设为 `0` 则仅挂地区组兜底）。
- **`current-airport`**：单机场订阅去前缀回退匹配辅助（多值用逗号隔开）；留空时优先使用客户端传入的订阅名。
- **节点打标防双国旗**：已自带国旗的节点跳过关键词补标，避免因中转入口关键词被贴双国旗并跨区误归类。

### 2. 多窗口独立入站端口（`window-listeners` / `windowListeners`）
- 供指纹浏览器各窗口或本地工具直绑指定策略组，绕过分流规则且无需开启 TUN。
- **配置分工与覆写语义**：默认端口表统一维护在 `Scripts.js` 中，总开关 `windowListenersEnable` 默认保持 `false`。各端只需在本地 `Merge.yaml`（`window-listeners-enable: true`）或 Cloudflare KV（`"windowListenersEnable": true`）中按需打开开关即可继承默认表；若显式传入 `windowListeners`，则会**整数组替换**默认表（需保留的条目须一并列出）。单条可通过 `enable: false` 或留空 `port` / `proxy` 停用；目标策略组不存在或单份配置内端口冲突时自动跳过，不会引发内核报错。
- **默认号段规则与分配表**：采用 `178xx` 号段按十位分组，避免新增条目时重排既有端口（`1780x` 静态 IP、`1781x` 地区策略组且末位对应 `regionGroups` / `otherRegionGroup` 的 `id: 1–6`、`1782x` 业务策略组；`17828–17829` 机动预留）。默认 `type` 为 `mixed`、`listen` 为 `127.0.0.1`、`udp: false`（等效阻断浏览器 QUIC 回退 TCP）：

| 端口 | `name` | 绑定目标（`proxy`） | 默认状态 |
| :--- | :--- | :--- | :--- |
| `17801` | `in-static-us` | `🏠 静态 · 美国` | 预置 |
| `17802` | `in-static-jp` | `🏠 静态 · 日本` | 预置 |
| `17803–17809` | `in-static-<地区>` | 新增静态 IP | 预留 |
| `17811` | `in-region-us` | `🇺🇸 美国` | 预置 |
| `17812` | `in-region-ea` | `🌏 日韩新` | 预置 |
| `17813` | `in-region-hktw` | `🇨🇳 港澳台` | 预留 |
| `17814` | `in-region-eu` | `🇪🇺 欧洲` | 预留 |
| `17815` | `in-region-low` | `🛒 低价区` | 预留 |
| `17816` | `in-region-other` | `🗺️ 其他地区` | 预留 |
| `17820` | `in-direct` | `DIRECT` | 预留 |
| `17821` | `in-custom` | `🚩 CustomIP` | 预置 |
| `17822` | `in-overseas` | `✈️ Overseas` | 预置 |
| `17823` | `in-youtube` | `▶️ YouTube` | 预留 |
| `17824` | `in-ipmodify` | `🌎️ IPmodify` | 预留 |
| `17825` | `in-option` | `🔘 Option` | 预留 |
| `17826` | `in-game` | `🎮 Game` | 预留 |
| `17827` | `in-download` | `📥 Download` | 预留 |

- **指纹浏览器防 DNS 泄露要求**：在浏览器窗口配置 `178xx` 监听端口时，协议选择 **SOCKS5（勾选“远程 DNS 解析”）** 或 **HTTP 代理**，确保域名交由 Mihomo 沿绑定出口解析，不走操作系统本地 DNS。
- **远程启用与客户端兼容**：通过 Worker 启用 `windowListenersEnable: true` 会对共用同一 Worker 链接的所有端生效。部分专属客户端外壳会在加载配置前剥离或忽略 `listeners` 字段，是否支持需以实际端口监听结果为准。
- **多客户端并存与切换边界**：桌面端仅关闭系统代理或 TUN 通常不会停止后台 Mihomo 内核，独立端口仍被持续占用。若同机多个客户端配置了相同端口且未彻底退出前一个程序，后启端会因端口被占而跳过绑定，导致指纹浏览器流量静默串流至后台旧端；且中途退出旧端后，新端不会自动接管（须重启核心或重载配置）。日常多端并存建议仅在主力桌面端启用，其余端保持 `windowListenersEnable: false`；若确需跨端使用，可按习惯二选一：
  - **共用相同端口**：免改指纹浏览器代理配置，适合窗口多、日常单开场景，切换客户端前须彻底退出前一程序。
  - **分配不同端口段**（如主力端 `178xx`、备用端 `179xx`）：彻底避免冲突与静默串流，适合偶尔双开或窗口较少的场景。

---

## 策略组、分流与防泄露 DNS 架构

### 策略组与按需探活
- **地区分组**：按国旗自动归类为 `🇺🇸 美国`、`🌏 日韩新`、`🇨🇳 港澳台`、`🇪🇺 欧洲`、`🛒 低价区`、`🗺️ 其他地区`（空组自动隐藏），首位挂载对应隐藏 `url-test` 自动测速组（仅测机场节点，绝不触及静态 IP）。
  - **分层探活策略**：主力三区（`🇺🇸 美国`、`🌏 日韩新`、`🇨🇳 港澳台`）保持 `lazy: false` 维持热态；`🇪🇺 欧洲`、`🛒 低价区`、`🗺️ 其他地区` 与全局 `📶 Auto` 设为 `lazy: true` 按需唤醒，消除空闲期双倍全量探活开销。
- **业务分组**：`🚩 CustomIP`（高风控 / AI / Google，静态 IP 置顶）、`🏠 静态 · <name>`、`✈️ Overseas`、`▶️ YouTube`、`🌎️ IPmodify`、`🔘 Option`、`🎮 Game`、`📥 Download`、`♾️ Final`、`📶 Auto`。

### 域 / IP 两阶段分流顺序
通过离线拆分将纯域名匹配与 IP 匹配彻底解耦，已知代理域名在第一阶段即可零本地 DNS 解析直接出站：

1. **阶段 1（零本地 DNS 解析）**
   - 局域网与 NTP 放行：`GEOIP,LAN,DIRECT,no-resolve`、UDP 123、`lan_direct`。
   - 探测与遥测屏蔽：拦截单栈 IPv4 探测、前端遥测及 `ping0.cc` QUIC，主站 `ping0.cc` 走 `🚩 CustomIP`。
   - 高优策略与广告拦截：`policy_customip`、`policy_direct`、`policy_proxy`、`policy_hktw`、`policy_unban`、`policy_reject`。
   - 可切属地国内站：`cn_ipmodify`（`XiaoHongShu` -> `🌎️ IPmodify`，置于国内直连之前）。
   - 国内直连与 Apple：`cn_direct`、`cn_apple` 及 `DOMAIN-SUFFIX,cn`。
   - **零 DNS 海外 QUIC 阻断**：命中 `mrs_dom_overseas_quic` 的 UDP 443 直接 `REJECT` 回退 TCP，不触发本地解析且不误杀国内 HTTP/3。
   - 海外业务域名与残余规则：`overseas_ai`、`overseas_youtube`、`overseas_google`、`overseas_bybit`、`overseas_microsoft`、`overseas_game`、`overseas_proxy`、`overseas_download`。
2. **阶段 2（IP 与长尾兜底）**
   - 未收录长尾海外 QUIC 阻断：非国内 IP 的 UDP 443 拦截。
   - 11 个两两互斥 IP-CIDR MRS 桶（含 `cn` 标记 `no-resolve`）。
   - `GEOIP,CN,DIRECT` -> `MATCH -> ♾️ Final`。

### 防污染 / 防泄露加密 DNS 与嗅探
- **默认海外 DoH 兜底**：开启 `fake-ip` 与 `respect-rules`，默认 `nameserver` 设为经 `#📶 Auto` 代理的海外 DoH（`1.1.1.1`、`8.8.8.8`）。任何未收录的海外域名均不触碰国内公共 DNS，杜绝 DNS 泄露与污染，且不触发静态 IP 并发风控。
- **国内直连白名单**：`+.cn`、`+.lan`、`+.local`、`localhost`、`captive.apple.com`、`+.push.apple.com` 以及 `DIRECT` / `📥 Download` 域名规则集显式绑定国内加密 DoH `#DIRECT`；`proxy-server-nameserver` 与 `direct-nameserver` 同锁 `#DIRECT`，避免解析循环依赖。
- **可切换策略组动态跟随**：`🌎️ IPmodify`、`🔘 Option` 及所有海外策略组的域名规则集均按 `#策略组名` 跟随出口解析，并开启 `direct-nameserver-follow-policy: false`——当两组选 `DIRECT` 时自动走国内加密 `direct-nameserver` 避免直连海外 DoH 超时；切向海外或静态 IP 时解析出口同步切换。
- **域名嗅探（Sniffer）**：仅明文 HTTP 开启 `override-destination`，TLS 与 QUIC 仅提取 SNI 用于分流；`+.apple.com` 与 `+.icloud.com` 保留在 Sniffer 跳过列表并移出 `fake-ip-filter`，兼顾服务稳定与 `🔘 Option` 动态切出口。

---

## 静态 IP 链路测速与定时自动化（`bench_static_chain.py`）

### 协同协议、三阶段流水线与双层隔离
`Scripts.js` v4.0.0 与 `bench_static_chain.py` v0.6 通过三条内部命名协议协同：
- **独享前置选择器**：`🧪 测速前置|<storageKey>`（每个静态 IP 各自独立，兼容旧版共享 `🧪 测速前置` 自动降级串行）。
- **隐藏测速探针**：`🧪 静态测速探针|<显示名>|<存储键>`（`dialer-proxy` 指向专属前置选择器；独立 IP 以 `host:port` 为主键，共享网关附加 `username` 的 FNV-1a 哈希）。
- **隐藏订阅标识**：`🧪 订阅标识|<当前订阅名>`（透传客户端当前激活的真实订阅名，零网络开销）。

核心调度与防护机制：
- **阶段 0 前置并发粗筛**：先直测机场前置节点自身连通性（默认 24 并发、3500 ms 超时，零静态 IP 触碰），秒级剔除死节点并记为 `phase=0` 失败样本维持可用率正常衰减，消除 5 秒级链式超时阻塞。
- **跨 IP 并行 + 单 IP 严控并发 = 1**：多个不同静态 IP 通过独立前置选择器多线程并行测速；每个静态 IP 内部仍严格保持并发 = 1、单次间隔 ≥ `0.30s`。所有 SQLite 写入统一收口至主线程串行提交。
- **历史置信度分层采样**：某静态 IP 历史满 3 轮且存活节点 > 35 时自动启用——核心层（新节点 `<3` 次、Top 30、达标边界 `1.15x`、每机场保底前 3）每轮必测；观察层隔轮（≥ 10h，单轮最多 25 个）抽测；冷宫层周期复苏（≥ 48h，单轮最多 10 个）。被跳过的存活节点不写入假样本，仅以近期历史分作虚拟基线保持跨 IP `rel_score` 无偏。
- **本地隐私配置与双层隔离**：通过 `--init-config` 生成 `results/bench_config.local.json` 集中管理控制端口、`secret` 与 `MAIN_SUBSCRIPTION_NAMES`。订阅名不在白名单内，或未配白名单时与已知/主库机场交集不足 2 家，均自动隔离至 `results/profiles/<名称>/`。
- **全局单锁与异常熔断**：全工作区共用 `results/.bench.lock` 禁止多进程并发；连续 5 次断连、阶段 0 存活为 0 或整轮 100% 超时自动熔断，拒绝写库且不覆盖现有导出。

历史评分采用 14 天单 IP 指数衰减、晚高峰（`19:30–23:30`）`1.4x` 加权与贝叶斯平滑，导出两份产物：
- `latest_recommendation.yaml`：含评分注释，直接复制到 `Merge.yaml` 对应静态 IP 的 `nodes`。
- `latest_recommendation_worker.json`：严格 JSON，直接复制 `"nodes"` 数组到 Cloudflare KV 的 `PRIVATE_CONFIG`。

### 手动运行与常用命令

```bash
# 首次使用：在 results/ 下生成本地隐私配置文件 bench_config.local.json
python bench_static_chain.py --init-config

# 自动探测在线客户端并交互选择静态 IP 测速
python bench_static_chain.py

# 非交互全量测速（多静态 IP 自动跨 IP 并行；定时任务默认附加 --client verge --only-main）
python bench_static_chain.py --all
python bench_static_chain.py --client verge --only-main --all

# 测速控制开关：强制关闭分层采样做全量复查 / 强制多 IP 串行 / 跳过阶段 0 粗筛
python bench_static_chain.py --all --full
python bench_static_chain.py --all --serial
python bench_static_chain.py --all --no-prescreen

# 指定测速专属客户端（结果自动隔离至 results/profiles/<配置profile>/）
python bench_static_chain.py --client exclusive

# 在 Clash Verge 临时切回单机场订阅测速（自动隔离，不污染主聚合库）
python bench_static_chain.py --client verge --airport "机场A"

# 临时测试未写入本地配置的新客户端端口
python bench_static_chain.py --controller [http://127.0.0.1:9091](http://127.0.0.1:9091) --profile "新机场" --airport "新机场"

# 仅测指定静态 IP（填 Merge.yaml 中的 name 或 IP:端口）
python bench_static_chain.py --target "美国"

# 仅刷新历史榜单并重新导出（可加 --profile 查看隔离工作区）
python bench_static_chain.py --report-only
python bench_static_chain.py --report-only --profile exclusive

# 查看全部客户端状态、生效探针（核对「独立前置」标注）与隔离工作区 / 查看或合并机场历史
python bench_static_chain.py --list-targets
python bench_static_chain.py --list-airports
python bench_static_chain.py --merge-airport "旧机场名" "新机场名"
```

### 定时自动测速与运维边界
- **Windows**：在脚本目录运行 `setup_bench_task.ps1` 注册计划任务（默认每日 `11:00`、`16:00`、`20:30`、`22:45` 后台静默执行，锁定 `--client verge --only-main`）：
  ```powershell
  # 注册或更新定时任务（修改脚本顶部时间/客户端后重跑覆盖）
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1

  # 注册并立即试跑一次
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1 -RunNow

  # 卸载定时任务
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1 -Uninstall
  ```
- **macOS / Linux**：通过 `launchd` 或 `cron` 定时调用 `python3 /绝对路径/bench_static_chain.py --client verge --only-main --all >> /绝对路径/results/bench.log 2>&1`。
- **半自动生效与清理**：定时任务仅落库与刷新导出，建议每 1–2 周人工核对导出文件后再同步至 `Merge.yaml` 与 Cloudflare KV；`results/bench.log` 为追加写入，建议每隔数月手动清理一次。

---

## 高频运维与排障命令速查

### 1. Worker 强制刷新与缓存核查
推送新版 `Scripts.js` 到 GitHub 后，如需跳过 60 秒边缘缓存立刻同步至 FlClash / 专属客户端：

```bash
# 仅检查响应状态与边缘缓存头（不打印含凭据的正文）
curl -I "https://<Worker域名>/script.js?token=<ACCESS_TOKEN>"

# 强制穿透边缘缓存并刷新为 GitHub 最新公开脚本（返回头 X-Upstream-Cache: BYPASS）
curl -I "https://<Worker域名>/script.js?token=<ACCESS_TOKEN>&refresh=1"
```

浏览器直接访问 `https://<Worker域名>/script.js?token=<ACCESS_TOKEN>&refresh=1` 同样可立即刷新边缘缓存，之后在客户端重新拉取原链接即可。

### 2. DNS 泄露 / 分流检测前的清缓存操作
执行 DNS 泄露测试（如 `browserleaks.com/dns`、`ipleak.net`）或切换 `🌎️ IPmodify` / `🔘 Option` 策略组验证出口前，建议按「系统 -> 内核 -> 浏览器」顺序清空缓存与旧连接：

```powershell
# Windows：清空系统 DNS 缓存
ipconfig /flushdns
```

```bash
# macOS：清空系统 DNS 缓存
sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder
```

```bash
# Mihomo REST API（将 9097 与 <secret> 替换为实际控制端口和密钥；无密钥去掉 -H 参数）
# 1) 清空 Fake-IP 映射缓存
curl -X POST "[http://127.0.0.1:9097/cache/fakeip/flush](http://127.0.0.1:9097/cache/fakeip/flush)" -H "Authorization: Bearer <secret>"

# 2) 清空内核 DNS 缓存（Mihomo v1.19+）
curl -X POST "[http://127.0.0.1:9097/cache/dns/flush](http://127.0.0.1:9097/cache/dns/flush)" -H "Authorization: Bearer <secret>"

# 3) 关闭全部现有活跃连接，确保刚切换的策略组立即生效
curl -X DELETE "[http://127.0.0.1:9097/connections](http://127.0.0.1:9097/connections)" -H "Authorization: Bearer <secret>"
```

- **桌面浏览器**：在 Chrome / Edge 地址栏访问 `chrome://net-internals/#dns` 点击 **Clear host cache**，再访问 `chrome://net-internals/#sockets` 点击 **Flush socket pools**；高防泄露场景须在浏览器「隐私与安全 -> 安全」中关闭自带安全 DNS（DoH）。
- **Android 端**：开关一次飞行模式（或开关系统「私人 DNS」），并在客户端内重启核心或关闭全部现有连接。

### 3. Mihomo 运行状态核查与规则本地干跑

```bash
# 查看 Mihomo 当前内存占用（需配合 wscat/websocat 或客户端面板；HTTP 可直接查版本与规则提供商状态）
curl -s "[http://127.0.0.1:9097/version](http://127.0.0.1:9097/version)" -H "Authorization: Bearer <secret>"
curl -s "[http://127.0.0.1:9097/providers/rules](http://127.0.0.1:9097/providers/rules)" -H "Authorization: Bearer <secret>"

# 强制刷新某一条规则集（例如刚修改并重编了个人 policy_customip）
curl -X PUT "[http://127.0.0.1:9097/providers/rules/mrs_dom_policy_customip](http://127.0.0.1:9097/providers/rules/mrs_dom_policy_customip)" -H "Authorization: Bearer <secret>"

# 本地修改 Rules/* 后快速干跑等价回归校验（无需安装 mihomo 二进制）
python config/ClashVerge/build_mrs_rules.py --repo-root . --out-dir /tmp/mrs-dryrun --skip-compile
```

### 4. 独立监听端口占用与出站验证
验证专属客户端是否支持 `listeners`，或排查多客户端切换时端口归属与释放状态（以下以端口 `17801` 为例，`<PID>` 替换为实际查到的进程号）：

```powershell
# Windows（PowerShell）：查看端口监听状态与占用进程 PID
netstat -ano | findstr ":17801"

# 核对进程名与可执行文件路径：将 12345 替换为上一步末尾的数字(即 PID)；多客户端内核常同名，按路径区分最准确；若 Path 为空，改用管理员权限执行或在任务管理器「详细信息」中右键打开文件位置）
Get-Process -Id 12345 | Select-Object ProcessName, Path

# 通过独立端口发起出站请求（socks5h 确保远程解析域名）
curl.exe -x socks5h://127.0.0.1:17801 [https://api.ipify.org](https://api.ipify.org)
```

```bash
# macOS / Linux：仅筛选 TCP LISTEN 状态（开启服务模式或 TUN 以 root 运行内核时需加 sudo）
lsof -nP -iTCP:17801 -sTCP:LISTEN

# 核对进程名与可执行文件路径：将 12345 替换为上一步末尾的数字(即 PID)，确认归属哪个客户端
ps -p 12345 -o pid,args

# 通过独立端口发起出站请求，核对出口 IP 及客户端连接面板记录
curl -x socks5h://127.0.0.1:17801 [https://api.ipify.org](https://api.ipify.org)
```

- **结果判定**：出现 `LISTENING` / `LISTEN` 行表示端口正被占用，无输出（或仅剩 `TIME_WAIT`）表示已释放。需同时确认占用进程路径指向当前目标客户端，且 `curl` 返回对应策略组的出口 IP；在客户端界面关闭代理开关前后各执行一次，可判断该客户端关闭代理时是否真正释放端口。若启用配置后无任何监听记录且核心日志无冲突报错，则说明客户端外壳忽略或剥离了 `listeners` 字段。