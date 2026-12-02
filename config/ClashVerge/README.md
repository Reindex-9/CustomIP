# Mihomo 全局覆写配置说明

本目录维护适用于 **Clash Verge**、**FlClash** 等 Mihomo（Clash.Meta）内核客户端的全局预处理脚本、隐私分离注入组件及静态 IP 测速工具（当前对应 `Scripts.js` v3.4.2）。

## 目录文件与生效优先级

| 文件 | 作用 | 隐私边界 |
| :--- | :--- | :--- |
| [`Scripts.js`](./Scripts.js) | 全局预处理脚本：节点打标、地区分组、静态 IP 链式构建、端口监听、五阶段分流与分域加密 DNS | 公开安全，无凭据 |
| [`Merge.yaml`](./Merge.yaml) | Clash Verge 全局扩展覆写模板：填写静态 IP 凭据、前置节点池与多窗口端口 | 仅作模板，本地填写真实值勿提交 |
| [`worker.js`](./worker.js) | Cloudflare Worker 服务端脚本：校验 `token` 并动态将私密配置注入公开 `Scripts.js` | 公开安全，凭据读自 KV / 环境变量 |
| [`WorkerPrivateConfig.json`](./WorkerPrivateConfig.json) | Cloudflare KV / 环境变量用的私密配置 JSON 模板（与 `Merge.yaml` 字段对应） | 仅作模板，真实值存 Cloudflare 后台 |
| [`bench_static_chain.py`](./bench_static_chain.py) | 电脑端静态 IP 链路测速脚本，通过 Mihomo REST API 与脚本内置探针联动 | 公开安全 |

配置读取顺序为：`原始订阅 -> Merge.yaml -> Scripts.js`，同一参数按以下优先级覆盖：

```text
Merge.yaml 对应字段 > 旧版 static-proxy > REMOTE_STATIC_CONFIG（Worker 动态注入）> STATIC_CONFIG（脚本默认）
```

`Merge.yaml` 中的自定义临时字段在 `Scripts.js` 读取完毕后会自动从最终配置中清除，不会触发 Mihomo 未知字段校验警告。

---

## 多端部署指南

### 1. Clash Verge（桌面端推荐）
1. 在「全局扩展脚本」中导入或粘贴 `Scripts.js`：
   `https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ClashVerge/Scripts.js`
2. 复制本目录 [`Merge.yaml`](./Merge.yaml) 模板内容到客户端「全局扩展覆写（Merge）」，按需填写静态 IP `endpoint`(ip:port:user:pass)、前置 `nodes` 列表与 `window-listeners` 端口。
3. 刷新订阅即可生效；后续更新 `Scripts.js` 不会影响本地 `Merge.yaml` 中的隐私配置。

### 2. FlClash（远程自动更新 + 隐私隔离方案）
FlClash（v0.9.4+）会对通过 URL 导入的脚本自动执行远程拉取更新，直接绑定 GitHub 公开链接会覆盖本地手动补填的节点凭据。采用本目录的 [`worker.js`](./worker.js) 配合 **Cloudflare Workers KV** 实现云端动态拼装：

1. **存放私密配置（Workers KV）**：
   * 在 Cloudflare 创建 KV 命名空间，新建键 `PRIVATE_CONFIG`。
   * 复制本目录 [`WorkerPrivateConfig.json`](./WorkerPrivateConfig.json) 模板，填入真实的静态 IP 连接串与 `nodes` 列表后存入该键（键名同时兼容 `STATIC_CONFIG` 驼峰与 `Merge.yaml` 短横线写法）。
2. **部署 Worker 并配置绑定与变量**：
   * 新建 Cloudflare Worker，将 [`worker.js`](./worker.js) 完整代码粘贴并部署。
   * **KV 绑定**：变量名填 `CONFIG_KV`，绑定上述 KV 命名空间（未绑定 KV 时自动回退读取同名环境变量 `PRIVATE_CONFIG`）。
   * **环境变量**：`ACCESS_TOKEN`（Secret，32 位以上纯字母数字访问密钥）、`GITHUB_RAW_URL`（Text，指向本仓库 `Scripts.js` Raw 直链）。
3. **导入客户端与工作原理**：
   * 在 FlClash 中通过 URL 导入 `https://<Worker域名>/script.js?token=<ACCESS_TOKEN>`。
   * 每次自动更新时，Worker 校验 `token` 后拉取 GitHub 最新 `Scripts.js`，将脚本中的 `/*__REMOTE_STATIC_CONFIG__*/null` 占位符替换为 KV 内的 JSON 并以 `Cache-Control: no-store, private` 返回。
4. **安全与运维提示**：
   * GitHub 公开文件与历史提交不包含任何凭据；真正等同于明文凭据的是**带 `token` 的完整 Worker 链接**及**客户端本地落盘脚本**，切勿外发或截图泄露。
   * 链接若疑泄露，在 Cloudflare 更换 `ACCESS_TOKEN` 部署后旧链接立即返回 `404`。
   * 默认 `*.workers.dev` 在国内直连环境下常不可达，建议绑定自定义域名或在代理开启状态下更新脚本；KV 修改保存后最多约有 60 秒全球同步延迟。
   * 如不希望使用任何云服务，可在 FlClash 中新建纯本地静态脚本粘贴内容并删除 URL 导入项，以切断自动拉取（代价是公开脚本更新时需手动同步）。
5. **小白备忘**
   * 修改私密配置：`存储和数据库` -> `Workers KV` -> 选择项目进入 ->`KV对` -> 编辑
   * 修改 `Scripts.js` 地址： `计算` -> `Workers和Pages` -> 设置

---

## 核心配置项说明

### 1. 静态 IP 配置（`static-proxies` / `staticProxies`）
* 每条有效配置自动生成独立手动选择组 `🏠 静态 · <name>` 与隐藏测速探针 `🧪 静态测速探针|<name>|<storageKey>`。
* `endpoint` 支持 `ip:port`、`ip:port:user:pass`、`[IPv6]:port:user:pass` 及 `socks5/http(s)://` URI 简写；`endpoint` 与 `server` 均留空则自动跳过。除简写外完整继承任意 Mihomo 标准协议字段（如 `tls`、`sni`、`uuid` 等）。
* `nodes`：填写经测速筛选后的机场前置节点列表，脚本按顺序截取当前订阅存活的前 `max-static-nodes`（默认 `15`）个生成链式节点，避免误触全组测速时高并发撞击静态 IP。
* `region`：前置地区组兜底，供 `nodes` 为空过渡或全部失效时应急。支持地区缩写（`US` / `HKTW` / `JPKRSG` / `EU` / `LOW` / `OTHER`）、国家 ISO 代码（如 `JP`、`SG`、`CA`）及旧版数字 `1–6`，多选用逗号分隔。
* `current-airport`：聚合订阅切回单机场订阅时的去前缀回退匹配辅助；留空时优先读取客户端传入的订阅名，不一致时手填机场名。

### 2. 多窗口独立入站端口（`window-listeners` / `windowListeners`）
* 供指纹浏览器各窗口直绑指定策略组，绕过分流规则且无需开启 TUN。
* `window-listeners-enable` 为总开关（`false` 或留空停用全部端口）；单条可通过 `enable: false` 或留空 `port`/`proxy` 停用。
* 内置防冲突校验：目标策略组/节点不存在，或端口与主配置端口/已有监听冲突时自动跳过，不会导致内核报错。
* `udp: false` 可等效阻断浏览器 QUIC 促使其回退 TCP。
* **多客户端并存建议**：同一设备同时运行 Clash Verge 与 FlClash 时，建议仅在桌面主力端启用监听端口，另一端保持 `windowListenersEnable: false`（`WorkerPrivateConfig.json` 默认关闭）以免端口抢占。

---

## 静态 IP 链路测速协同（`bench_static_chain.py`）

`Scripts.js` 为每个有效静态 IP 分配两条稳定协议标识，供同目录的 [`bench_static_chain.py`](./bench_static_chain.py) 通过 Mihomo REST API 调度：

* **隐藏前置选择器**：`🧪 测速前置`（存放全部有效机场节点，供外部脚本逐个切换）。
* **隐藏测速探针**：`🧪 静态测速探针|<显示名>|<存储键>`（以 `dialer-proxy` 指向 `🧪 测速前置`；独立 IP 以 `host:port` 为主键保证改名不丢历史，共享网关自动附加 `username` 的 FNV-1a 哈希区分）。

执行 `bench_static_chain.py` 完成两阶段扫描后，可查看四项输出报表：
1. 本次最优
2. 当前 IP 历史最优
3. 跨 IP 整体最优与机场底座榜
4. 推荐精选池（可直接整段粘贴回 `Merge.yaml` 或 Cloudflare KV 的 `nodes` 字段）

---

## 策略组与分流架构

### 策略组一览
* **地区分组**：按节点国旗自动归类为 `🇺🇸 美国`、`🌏 日韩新`、`🇨🇳 港澳台`、`🇪🇺 欧洲`、`🛒 低价区`、`🗺️ 其他地区`（空组自动隐藏），各组首位挂载对应的隐藏 `url-test` 测速组（仅测机场节点，不触及静态 IP）。
* **业务分组**：`🚩 CustomIP`（高风控/AI/Google，静态 IP 置顶）、`🏠 静态 · <name>`、`✈️ Overseas`、`▶️ YouTube`、`🌎️ IPmodify`、`🔘 Option`、`🎮 Game`、`📥 Download`、`♾️ Final`、`📶 Auto`。

### 分流匹配顺序
1. **局域网与 NTP 放行**：`GEOIP,LAN`、UDP 123 及阶段 A（`LocalAreaNetwork`）。
2. **探测与遥测屏蔽**：拦截单栈 IPv4 探测域名、前端遥测及 `ping0.cc` QUIC，主站 `ping0.cc` 走 `🚩 CustomIP`。
3. **阶段 B（高优策略与广告拦截）**：个人 `Policies/*`、`UnBan`、`Hijacking`、`BanAD`、`BanProgramAD`。
4. **阶段 C（可切属地国内站）**：`XiaoHongShu` -> `🌎️ IPmodify`（置于国内直连之前，防被 `.cn` 或 `ChinaDomain` 截胡）。
5. **阶段 D（国内直连与 Apple）**：`HoYoverse`、`ChinaMedia`、`ChinaDomain`、`Apple` 及 `DOMAIN-SUFFIX,cn`。
6. **海外 QUIC 阻断**：拦截非国内 IP 的 UDP 443，促使海外站点回退 TCP（置于国内直连之后，保障国内 HTTP/3 正常）。
7. **阶段 E（海外业务与兜底）**：`AI`、`YouTube`、`Google`、`Bybit`、`Microsoft`、`Game`、`Telegram`、`ProxyMedia`、`ProxyGFWlist`、`Download`、`ChinaIp`、`GEOIP,CN`、`MATCH -> ♾️ Final`。

### DNS 与嗅探
* **分域加密 DNS**：开启 `fake-ip` 与 `respect-rules`；国内与直连类策略组走阿里/腾讯 DoH，代理类规则集通过 `#策略组名` 绑定海外 DoH，使 DNS 解析出口随策略组切换同步跟随。
* **域名嗅探（Sniffer）**：仅对明文 HTTP 开启 `override-destination`，TLS 与 QUIC 仅提取 SNI 用于分流，避免改写目标 IP 引发证书校验或风控异常。

---

