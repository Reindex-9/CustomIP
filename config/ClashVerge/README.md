# Mihomo 全局覆写配置说明

本目录维护适用于 **Clash Verge**、**FlClash** 等 Mihomo（Clash.Meta）内核客户端的全局预处理脚本、隐私分离注入组件及静态 IP 链式测速工具（当前对应 `Scripts.js` v3.4.2）。

## 目录结构与生效优先级

| 文件 / 目录 | 作用 | 隐私边界 |
| :--- | :--- | :--- |
| [`Scripts.js`](./Scripts.js) | 全局预处理脚本：节点打标、地区分组、静态 IP 链式构建、端口监听、五阶段分流与分域加密 DNS | 公开安全，无凭据 |
| [`Merge.yaml`](./Merge.yaml) | Clash Verge 全局扩展覆写模板：填写静态 IP 凭据、前置节点池与多窗口端口 | 仅作模板，本地填写真实值勿提交 |
| [`worker.js`](./worker.js) | Cloudflare Worker 服务端脚本：校验 `token` 并动态将私密配置注入公开 `Scripts.js` | 公开安全，凭据读自 KV / 环境变量 |
| [`worker_private_config.json`](./worker_private_config.json) | Cloudflare KV / 环境变量用的私密配置 JSON 模板（与 `Merge.yaml` 字段对应） | 仅作模板，真实值存 Cloudflare 后台 |
| [`bench_static_chain.py`](./bench_static_chain.py) | 电脑端静态 IP 链路测速脚本，通过 Mihomo REST API 与脚本内置探针联动 | 公开安全（填本地 `SECRET` 后勿提交） |
| [`setup_bench_task.ps1`](./setup_bench_task.ps1) | Windows 定时测速任务注册与卸载脚本，自动关联同目录测速脚本 | 公开安全 |
| `bench_results/` | 测速脚本自动生成的本地运行目录（历史数据库、推荐导出文件与运行日志） | 仅存本地，建议加入 `.gitignore` |

配置执行顺序为 `原始订阅 -> Merge.yaml -> Scripts.js`，同一参数按以下优先级覆盖：

```text
Merge.yaml 对应字段 > 旧版 static-proxy > REMOTE_STATIC_CONFIG（Worker 动态注入）> STATIC_CONFIG（脚本默认）
```

`Merge.yaml` 中的自定义临时字段在 `Scripts.js` 读取后会自动从最终配置中清除，不会触发 Mihomo 未知字段警告。

---

## 多端部署指南

### 1. Clash Verge（桌面端推荐）
1. 在「全局扩展脚本」中导入或粘贴 `Scripts.js`：
   ```text
   [https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ClashVerge/Scripts.js](https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ClashVerge/Scripts.js)
   ```
2. 复制 [`Merge.yaml`](./Merge.yaml) 模板内容到客户端「全局扩展覆写（Merge）」，按需填写静态 IP `endpoint`（如 `ip:port:user:pass`）、前置 `nodes` 列表与 `window-listeners` 端口。
3. 刷新订阅即可生效；后续更新公开 `Scripts.js` 不会覆盖本地 `Merge.yaml` 中的隐私配置。

### 2. FlClash（远程自动更新 + 隐私隔离方案）
FlClash（v0.9.4+）会对通过 URL 导入的脚本自动执行远程拉取，直接绑定 GitHub 公开链接会覆盖本地手动填写的节点凭据。采用 [`worker.js`](./worker.js) 配合 **Cloudflare Workers KV** 实现云端动态拼装：

1. **存放私密配置（Workers KV）**
   - 在 Cloudflare 创建 KV 命名空间，新建键 `PRIVATE_CONFIG`。
   - 复制 [`worker_private_config.json`](./worker_private_config.json) 模板，填入真实的静态 IP 连接串与 `nodes` 列表后存入该键（键名同时兼容 `STATIC_CONFIG` 驼峰与 `Merge.yaml` 短横线写法）。
2. **部署 Worker 并配置绑定与变量**
   - 新建 Cloudflare Worker，粘贴 [`worker.js`](./worker.js) 完整代码并部署。
   - **KV 绑定**：变量名填 `CONFIG_KV`，绑定上述 KV 命名空间（未绑定 KV 时自动回退读取同名环境变量 `PRIVATE_CONFIG`）。
   - **环境变量**：`ACCESS_TOKEN`（Secret，32 位以上纯字母数字访问密钥）、`GITHUB_RAW_URL`（Text，指向本仓库 `Scripts.js` Raw 直链）。
3. **导入客户端与工作原理**
   - 在 FlClash 中通过 URL 导入 `https://<Worker域名>/script.js?token=<ACCESS_TOKEN>`。
   - 每次拉取时，Worker 校验 `token` 后获取 GitHub 最新 `Scripts.js`，将脚本中的 `/*__REMOTE_STATIC_CONFIG__*/null` 占位符替换为 KV 内的 JSON，并以 `Cache-Control: no-store, private` 响应。
4. **安全与运维提示**
   - GitHub 公开文件与历史提交不包含任何凭据；真正等同于明文凭据的是**带 `token` 的完整 Worker 链接**及**客户端本地落盘脚本**，切勿外发或截图泄露。
   - 链接若疑泄露，在 Cloudflare 更换 `ACCESS_TOKEN` 并重新部署，旧链接立即返回 `404`。
   - 默认 `*.workers.dev` 在国内直连环境下常不可达，建议绑定自定义域名或在代理开启状态下更新脚本；KV 修改保存后全球同步最长约有 60 秒延迟。
   - 如不希望依赖云服务，可在 FlClash 中新建纯本地静态脚本粘贴内容并删除 URL 导入项以切断自动拉取（公开脚本更新时需手动同步）。
5. **Cloudflare 控制台快捷入口**
   - 修改私密配置：`存储和数据库` -> `Workers KV` -> 选择命名空间 -> `KV 对` -> 编辑 `PRIVATE_CONFIG`
   - 修改 `Scripts.js` 地址或密钥：`计算` -> `Workers 和 Pages` -> 进入对应 Worker -> `设置`

---

## 核心配置项说明

### 1. 静态 IP 配置（`static-proxies` / `staticProxies`）
- **自动建组与探针**：每条有效配置自动生成独立手动选择组 `🏠 静态 · <name>` 与隐藏测速探针 `🧪 静态测速探针|<name>|<storageKey>`。
- **`endpoint`**：支持 `ip:port`、`ip:port:user:pass`、`[IPv6]:port:user:pass` 及 `socks5/http(s)://` URI 简写；`endpoint` 与 `server` 均留空则自动跳过。除简写外完整继承任意 Mihomo 标准协议字段（如 `tls`、`sni`、`uuid` 等）。
- **`nodes`**：填入测速筛选后的机场前置节点列表。脚本按序截取当前订阅存活的前 `max-static-nodes`（默认 `15`）个生成链式节点，避免误触全组测速时高并发撞击静态 IP。
- **`region`**：前置地区组兜底，供 `nodes` 为空过渡或全部失效时应急。支持地区缩写（`US` / `HKTW` / `JPKRSG` / `EU` / `LOW` / `OTHER`）、国家 ISO 代码（如 `JP`、`SG`、`CA`）及旧版数字 `1–6`，多选用逗号分隔。
- **`current-airport`**：聚合订阅切回单机场订阅时的去前缀回退匹配辅助；留空时优先读取客户端传入的订阅名，订阅名与机场名不一致时手填。

### 2. 多窗口独立入站端口（`window-listeners` / `windowListeners`）
- 供指纹浏览器各窗口直绑指定策略组，绕过分流规则且无需开启 TUN。
- `window-listeners-enable` 为总开关（`false` 或留空停用全部端口）；单条可通过 `enable: false` 或留空 `port` / `proxy` 停用。
- 内置防冲突校验：目标策略组/节点不存在，或端口与主配置端口/已有监听冲突时自动跳过，不会导致内核报错。
- `udp: false` 可等效阻断浏览器 QUIC 促使其回退 TCP。
- **多客户端并存建议**：同一设备同时运行 Clash Verge 与 FlClash 时，仅在桌面主力端启用监听端口，另一端保持 `windowListenersEnable: false`（`WorkerPrivateConfig.json` 默认关闭）以防端口抢占。

---

## 静态 IP 链路测速与定时自动化（`bench_static_chain.py`）

### 协同机制与输出产物
`Scripts.js` 为每个有效静态 IP 分配两条内部协议标识，供 [`bench_static_chain.py`](./bench_static_chain.py) 通过 Mihomo REST API 执行低并发两阶段测速（严格并发 = 1，单次探测间隔 0.30 秒）：
- **隐藏前置选择器**：`🧪 测速前置`（存放全部有效机场节点，供外部脚本串行切换）。
- **隐藏测速探针**：`🧪 静态测速探针|<显示名>|<存储键>`（以 `dialer-proxy` 指向 `🧪 测速前置`；独立 IP 以 `host:port` 为主键保证改名不丢历史，共享网关自动附加 `username` 的 FNV-1a 哈希区分）。

历史评分采用 14 天单 IP 指数时间衰减、晚高峰（`19:30–23:30`）`1.4x` 加权与贝叶斯平滑。全部产物统一输出至同级 `bench_results/` 目录：
- `static_chain_history.db`：SQLite 历史测速样本库。
- `latest_recommendation.yaml`：含评分注释的推荐节点池，直接复制到 `Merge.yaml` 对应静态 IP 的 `nodes` 字段。
- `latest_recommendation_worker.json`：无注释严格 JSON，直接复制 `"nodes"` 数组到 Cloudflare KV 的 `PRIVATE_CONFIG`。
- `bench.log`：定时任务运行日志。

### 手动运行与常用命令
首次使用前，在 `bench_static_chain.py` 顶部填写与 Clash Verge 外部控制一致的 `CONTROLLER`（默认 `http://127.0.0.1:9097`）与 `SECRET`：

```bash
# 交互选择静态 IP 测速（多探针时弹出菜单）
python bench_static_chain.py

# 非交互全量串行测速（定时任务使用）
python bench_static_chain.py --all

# 仅测指定静态 IP（填 Merge.yaml 中的 name 或 IP:端口）
python bench_static_chain.py --target "美国"

# 不执行新测速，仅刷新历史榜单并重新导出 YAML/JSON
python bench_static_chain.py --report-only

# 查看当前生效探针与历史库记录 / 合并改名后的机场历史
python bench_static_chain.py --list-targets
python bench_static_chain.py --list-airports
python bench_static_chain.py --merge-airport "旧机场名" "新机场名"
```

### 定时自动测速
- **Windows**：使用同目录的 [`setup_bench_task.ps1`](./setup_bench_task.ps1) 注册任务计划（默认每日 `11:00`、`16:00`、`20:30`、`22:45` 执行，后台静默运行、支持开机补跑与防重叠）。在脚本所在目录打开终端执行：
  ```powershell
  # 注册或更新定时任务（如需调整时间，先修改脚本顶部的 $ScheduleTimes 再重新执行）
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1

  # 注册并立即试跑一次
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1 -RunNow

  # 卸载定时任务
  powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1 -Uninstall

  # 脚本更新目录，重新注册，覆盖旧路径
   cd .\config\ClashVerge
   powershell -ExecutionPolicy Bypass -File .\setup_bench_task.ps1
  ```
  也可按 `Win + R` 运行 `taskschd.msc`，在「任务计划程序库」中直接查看、停用或调整 `ClashStaticChainBench`。
- **macOS / Linux**：使用系统自带的 `launchd` 或 `cron` 定时调用 `python3 /绝对路径/bench_static_chain.py --all` 并将输出重定向至 `bench_results/bench.log` 即可。

### 自动测速运维边界
- **半自动生效机制**：定时任务仅负责持续采样落库并刷新 `bench_results/` 中的导出文件,建议每隔 1–2 周人工核对导出文件后再同步上线，避免单次网络波动污染生产配置。
- **严禁并发运行**：所有探针共用 `🧪 测速前置`，定时任务执行期间切勿同时手动运行测速脚本，否则会互相切换前置节点导致样本失真。
- **运行前提与日志清理**：触发测速时 Clash Verge 需处于运行状态；`bench_results/bench.log` 为追加写入，建议每隔数月手动清理一次。

---

## 策略组与分流架构

### 策略组一览
- **地区分组**：按节点国旗自动归类为 `🇺🇸 美国`、`🌏 日韩新`、`🇨🇳 港澳台`、`🇪🇺 欧洲`、`🛒 低价区`、`🗺️ 其他地区`（空组自动隐藏）；各组首位挂载对应的隐藏 `url-test` 自动测速组（仅测机场节点，不触及静态 IP）。
- **业务分组**：`🚩 CustomIP`（高风控 / AI / Google，静态 IP 置顶）、`🏠 静态 · <name>`、`✈️ Overseas`、`▶️ YouTube`、`🌎️ IPmodify`、`🔘 Option`、`🎮 Game`、`📥 Download`、`♾️ Final`、`📶 Auto`。

### 分流匹配顺序
1. **局域网与 NTP 放行**：`GEOIP,LAN`、UDP 123 及阶段 A（`LocalAreaNetwork`）。
2. **探测与遥测屏蔽**：拦截单栈 IPv4 探测域名、前端遥测及 `ping0.cc` QUIC，主站 `ping0.cc` 走 `🚩 CustomIP`。
3. **阶段 B（高优策略与广告拦截）**：个人 `Policies/*`、`UnBan`、`Hijacking`、`BanAD`、`BanProgramAD`。
4. **阶段 C（可切属地国内站）**：`XiaoHongShu` -> `🌎️ IPmodify`（置于国内直连之前，防被 `.cn` 或 `ChinaDomain` 截胡）。
5. **阶段 D（国内直连与 Apple）**：`HoYoverse`、`ChinaMedia`、`ChinaDomain`、`Apple` 及 `DOMAIN-SUFFIX,cn`。
6. **海外 QUIC 阻断**：拦截非国内 IP 的 UDP 443，促使海外站点回退 TCP（置于国内直连之后，保障国内 HTTP/3 正常）。
7. **阶段 E（海外业务与兜底）**：`AI`、`YouTube`、`Google`、`Bybit`、`Microsoft`、`Game`、`Telegram`、`ProxyMedia`、`ProxyGFWlist`、`Download`、`ChinaIp`、`GEOIP,CN`、`MATCH -> ♾️ Final`。

### DNS 与嗅探
- **分域加密 DNS**：开启 `fake-ip` 与 `respect-rules`；国内与直连类策略组走阿里/腾讯 DoH，代理类规则集通过 `#策略组名` 绑定海外 DoH，使 DNS 解析出口随策略组切换同步跟随。
- **域名嗅探（Sniffer）**：仅对明文 HTTP 开启 `override-destination`，TLS 与 QUIC 仅提取 SNI 用于分流，避免改写目标 IP 引发证书校验或风控异常。
