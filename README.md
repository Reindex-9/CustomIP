# CustomIP

自用网络分流规则集与 Mihomo 内核全局覆写配置仓库。当前主力方案已全面迁移至 **Mihomo JS 全局覆写脚本 + 私有配置分离注入**，旧版 ACL4SSR 订阅转换与 iOS 客户端配置保留在底部归档区。

## 仓库结构

```text
CustomIP/
├── config/
│   ├── ClashVerge/
│   │   ├── README.md                  # Mihomo 覆写体系完整文档（部署、私密注入、测速协同）
│   │   ├── Scripts.js                 # Mihomo 全局预处理脚本（适用于 Clash Verge / FlClash）
│   │   ├── Merge.yaml                 # Clash Verge 本地全局扩展覆写模板
│   │   ├── worker.js                  # Cloudflare Worker 动态注入服务端脚本（FlClash 适配）
│   │   ├── WorkerPrivateConfig.json   # Cloudflare KV / 环境变量私密配置模板
│   │   └── bench_static_chain.py      # 电脑端静态 IP 链路两阶段测速脚本
│   ├── ShodowrocketConfig.conf        # [归档] Shadowrocket 配置
│   ├── QuantumulX_MyConfig.conf       # [归档] Quantumult X 配置
│   └── ACL4SSRrules.ini               # [归档] ACL4SSR 订阅转换规则
├── Rules/
│   ├── Policies/                      # 通用策略自定义规则（按出站策略划分）
│   ├── RuleSets/                      # 专项服务自定义规则（按服务或厂商划分）
│   └── Rewrites/                      # 重写规则
├── backups/                           # 历史配置与规则备份
└── README.md
```

## 当前主力方案（Mihomo 内核）

适用于 **Clash Verge**、**FlClash** 等基于 Mihomo（Clash.Meta）内核的客户端。完整部署流程、多端隐私分离方案与排错见 [config/ClashVerge/README.md](./config/ClashVerge/README.md)。

* **公开覆写脚本 Raw 直链**：
  `https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ClashVerge/Scripts.js`
* **架构要点**：
  * **公开与隐私解耦**：仓库内 `Scripts.js` 不含任何节点凭据或个人端口；Clash Verge 通过本地 `Merge.yaml` 覆写私密项，FlClash 通过 `worker.js`（Cloudflare Worker + KV）在拉取时动态注入，兼顾远程自动更新与零凭据泄露。
  * **多静态 IP 链式代理**：通过 `dialer-proxy` 自动生成独立手动组与隐藏测速探针，避免后台自动测速触发静态 IP 风控。
  * **电脑端链路测速协同**：配合 `bench_static_chain.py` 执行两阶段扫描，输出四项报表（本次最优、当前 IP 历史最优、跨 IP 整体最优与机场底座榜、推荐精选池），用于维护静态 IP 优质前置节点池。
  * **多窗口独立入站端口**：按需为指纹浏览器不同窗口分配独立本地监听端口，直绑指定策略组并绕过全局分流。

## 自定义规则集（`Rules/`）

`Scripts.js` 直接拉取本仓库 `Rules/` 下的规则文件（配合上游精选规则集与分域加密 DNS）。

| 目录 | 划分维度 | 现有文件与用途 |
| :--- | :--- | :--- |
| `Rules/Policies/` | 按策略划分 | `CustomIP.list`（高风控/静态 IP 出口）、`Direct.list`（强制直连）、`Proxy.list`（通用代理）、`HKTW.list`（港澳台）、`Reject.list`（拦截） |
| `Rules/RuleSets/` | 按服务/厂商划分 | `AI.list`（AI 服务走 `🚩 CustomIP`）、`Bybit.list`（走 `🇨🇳 港澳台`） |
| `Rules/Rewrites/` | 重写规则 | 自用请求/响应重写留档 |

> 注：由于第三方镜像站不稳定，脚本内规则集统一采用 GitHub 原始链接 `https://raw.githubusercontent.com/...` 并经由 `📶 Auto` 策略组拉取。GitHub 文件提交后 `raw.githubusercontent.com` 存在约 5 分钟边缘缓存，本地调试需即时生效请直接修改客户端本地规则或临时更改文件名。

---

## 归档配置与速查备忘

<details>
<summary><strong>[归档]  iOS 配置、ACL4SSR 订阅转换备忘</strong></summary>

### App 配置下载
* **Shadowrocket**：`https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ShodowrocketConfig.conf`
  * 参考配置：`https://johnshall.github.io/Shadowrocket-ADBlock-Rules-Forever/lazy_group.conf`
* **Quantumult X**：`https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/QuantumulX_MyConfig.conf`

### ACL4SSR 在线订阅转换（已停用为主力）
> 注：订阅转换后端对较新协议（如 VLESS Reality、Hysteria2、AnyTLS 等）支持滞后，转换过程可能丢失节点，现仅作留档。

* 自定义配置 Raw 链：`https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/config/ACL4SSRrules.ini`
* 转换工具：`https://acl4ssr-sub.github.io/`
* 使用方法：进入「进阶模式」，导入机场订阅链接，将上述 `.ini` 文件地址填入远程配置栏，生成新订阅后导入客户端。
* 参考来源：
  * `https://github.com/Wzieee/custom-network-rules`
  * `https://github.com/ACL4SSR/ACL4SSR/tree/master/Clash/config`

</details>

<details>
<summary><strong>[速查] 规则匹配语法与通用规则优先级参考</strong></summary>

### 常用规则匹配参数
* **域名匹配**
  * `DOMAIN`：完整域名精确匹配（子域名 + 主域名 + 顶级域名，如 `docs.microsoft.com`）。
  * `DOMAIN-SUFFIX`：域名后缀匹配（匹配主域名及其全部子域名）。
  * `DOMAIN-KEYWORD`：域名关键字匹配（只要域名中包含指定字符串即命中）。
  * 域名结构示例：`docs.microsoft.com` 中 `docs` 为子域名，`microsoft.com` 为主域名，`.com` 为顶级域名。
* **IP 匹配**
  * `IP-CIDR` / `IP-CIDR6`：目标 IPv4 / IPv6 网段匹配。
  * `SRC-IP-CIDR`：源 IP 网段匹配。
  * `GEOIP`：基于 GeoIP 数据库按国家/地区代码匹配目标 IP 归属地。
* **端口与进程**
  * `DST-PORT` / `SRC-PORT`：目标端口 / 源端口匹配。
  * `PROCESS-NAME`：源进程名匹配（如 `steam.exe`）。
* **复合与引用**
  * `AND` / `OR` / `NOT`：Mihomo 逻辑组合规则。
  * `RULE-SET`：引用 `rule-providers` 外部规则集。
  * `MATCH`：兜底全匹配（必须置于规则列表最末）。

### 通用规则集排序思路参考
| 顺序 | 类别 | 常见规则集示例 | 说明 |
| :---: | :--- | :--- | :--- |
| 1 | 局域网与豁免直连 | `LocalAreaNetwork.list`、`UnBan.list` | 最高优先级，防止内网与误杀域名走代理 |
| 2 | 广告与劫持拦截 | `BanAD.list`、`BanProgramAD.list`、`Hijacking.list` | 去广告、反运营商劫持 |
| 3 | 个人自定义策略 | `Policies/*` | 优先级高于通用分流，覆盖默认行为 |
| 4 | 国内可切属地与直连 | `ChinaDomain.list`、`ChinaMedia.list` | 置于海外 QUIC 阻断之前，避免误伤国内服务 |
| 5 | 专项代理与可选服务 | `AI.list`、`YouTube.list`、`Apple.list`、`Microsoft.list` | 按业务指定出口或手动切换 |
| 6 | 通用代理 | `ProxyMedia.list`、`ProxyGFWlist.list` | 常规海外流媒体与被墙域名 |
| 7 | IP 归属地兜底 | `ChinaIp.list`、`GEOIP,CN` | 纯 IP 规则建议加 `no-resolve` 跳过 DNS 解析 |
| 8 | 终极兜底 | `MATCH` | 未命中任何前置规则时的默认出口 |

> 早期排序参考：`https://gist.github.com/Teraflopst/d53f1dbc3dcc350154c1beba03290a4b`

</details>

<details>
<summary><strong>[排查] 远程配置拉取超时处理</strong></summary>

1. 遇到下载配置超时或 `context deadline exceeded` 时，先切换网络环境或确认当前代理连通后再刷新；必要时可直接将链接粘贴到浏览器下载后本地导入。
2. 如需临时使用 CDN 加速拉取公开文件，可使用 jsDelivr 格式：`https://cdn.jsdelivr.net/gh/<用户名>/<仓库名>@<分支名>/<路径>`（注意 CDN 存在较长缓存延迟，不适合高频调试）。

</details>
