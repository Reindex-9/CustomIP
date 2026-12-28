// =========================================================================
// Mihomo / Clash Verge 全局预处理脚本 v4.1.2 (2026-12-29)
// =========================================================================
// 结构导航：
//   [1] STATIC_CONFIG   远程私密注入点、个人静态代理与端口默认配置
//   [2] USER_CONFIG     地区分组、MRS 规则集、节点识别与低频调优参数
//   [3] INTERNAL & main 内部协议常量与主执行流水线
//   [4] 阶段实现与工具函数
// =========================================================================


// =========================================================================
// [1] 个人静态代理与端口配置 (STATIC_CONFIG)
// 优先级：Merge.yaml 对应字段 > 旧版 static-proxy > REMOTE_STATIC_CONFIG > 本配置块
// =========================================================================

// Worker 远程私密注入点（公开仓库固定保持 null，勿在注释或别处重复出现同一字面量）
// 拉取时由 Cloudflare Worker 替换为 JSON 对象；支持覆写 STATIC_CONFIG 中任意字段，兼容驼峰与 Merge 短横线键名
const REMOTE_STATIC_CONFIG = /*__REMOTE_STATIC_CONFIG__*/null;

const STATIC_CONFIG = {
  maxStaticNodes: 15,          // 单个静态 IP 面板最多显示的精选前置节点数（默认 15，防误触全组测速时高并发撞击静态 IP）
  maxRegionFallbackNodes: 25,  // nodes 对当前订阅无命中时，按 region 展开单节点链路的兜底上限（默认 25，设为 0 则仅挂地区组不展开）
  currentAirport: "",          // 单机场去前缀匹配辅助（客户端不传订阅名时手填，多值用逗号隔开）
  staticProxies: [
    // endpoint 与 server 均留空则跳过；除 endpoint 简写外也支持标准 Mihomo 协议字段
    {
      name: "美国",            // 面板名与测速目标名（勿留空或重名；改名会重置面板已记忆选项）
      type: "socks5",          // 支持 socks5、http、vless、trojan、ss、hysteria2 等
      endpoint: "",            // 支持 ip:port、ip:port:user:pass、[IPv6]:port:user:pass 或 URI
      udp: true,
      region: "US,EA,HKTW",    // 前置地区/国家兜底：nodes 无命中时，国家缩写仅展开对应国旗节点，地区组缩写/数字展开整组节点，底部均挂所属地区组兜底
      nodes: []                // 达标前置节点池（直接粘贴测速脚本输出的完整列表）
    },
    {
      name: "日本",
      type: "socks5",
      endpoint: "",
      udp: true,
      region: "JP,EA,HKTW",
      nodes: []
    }
  ],
  // 供指纹浏览器或本地工具直绑指定策略组，绕过分流规则且无需 TUN；目标不存在或单份配置内端口冲突时自动跳过
  // 默认号段：1780x 静态 IP、1781x 地区组（末位对应 regionGroups/otherRegionGroup 的 id 1-6）、1782x 业务组
  windowListenersEnable: false, // 独立入站端口总开关（默认关闭；在单端 Merge.yaml 或远程 KV 设为 true 按需开启，防同机双开冲突）
  windowListeners: [
    // 覆写语义：Merge.yaml 或远程 KV 传入 windowListeners 会整数组替换本表；仅需默认表时只需把开关设为 true
    // 单条停用可添加 enable: false 或留空 port/proxy；udp: false 等效阻断浏览器 QUIC 回退 TCP
    // 可选字段：enable (默认 true)、name (留空自动生成)、type (mixed/socks/http，默认 mixed)、listen (默认 127.0.0.1)
    { name: "in-static-us", port: 17801, proxy: "🏠 静态 · 美国", udp: false },
    { name: "in-static-jp", port: 17802, proxy: "🏠 静态 · 日本", udp: false },
    { name: "in-region-us", port: 17811, proxy: "🇺🇸 美国",       udp: false },
    { name: "in-region-ea", port: 17812, proxy: "🌏 日韩新",     udp: false },
    { name: "in-custom",    port: 17821, proxy: "🚩 CustomIP",   udp: false },
    { name: "in-overseas",  port: 17822, proxy: "✈️ Overseas",   udp: false }
  ]
};


// =========================================================================
// [2] 业务规则与策略配置 (USER_CONFIG)
// =========================================================================
const USER_CONFIG = {
  // 2.1 地区策略组（按国旗聚合，自动生成隐藏 url-test 组；仅主力三区保持 lazy: false 热态）
  regionGroups: [
    { id: 1, name: "🇺🇸 美国",   auto: "auto-us",   lazy: false, flags: ["🇺🇸"], aliases: ["US", "USA", "AMERICA"] },
    { id: 2, name: "🌏 日韩新", auto: "auto-ea",   lazy: false, flags: ["🇯🇵", "🇰🇷", "🇸🇬"], aliases: ["JPKRSG", "EA", "EASTASIA", "APAC"] },
    { id: 3, name: "🇨🇳 港澳台", auto: "auto-hktw", lazy: false, flags: ["🇭🇰", "🇹🇼", "🇲🇴"], aliases: ["HKTW", "HKTWMO", "GAT", "GREATERCHINA"] },
    { id: 4, name: "🇪🇺 欧洲",   auto: "auto-eu",   lazy: true,  flags: ["🇩🇪", "🇬🇧", "🇫🇷", "🇮🇹", "🇳🇱"], aliases: ["EU", "EUR", "EUROPE"] },
    { id: 5, name: "🛒 低价区", auto: "auto-low",  lazy: true,  flags: ["🇹🇷", "🇦🇷", "🇳🇬", "🇮🇳", "🇧🇷", "🇵🇭", "🇪🇬", "🇺🇦", "🇵🇰", "🇮🇩", "🇲🇾", "🇹🇭", "🇻🇳"], aliases: ["LOW", "CHEAP", "LOWPRICE"] }
  ],
  otherRegionGroup: { id: 6, name: "🗺️ 其他地区", auto: "auto-other", lazy: true, aliases: ["OTHER", "OTHERS", "MISC"] },

  // 2.2 离线预编译 MRS 规则产物根路径（由 GitHub Actions 自动编译并发布至 mrs-rules 分支）
  mrsBaseUrl: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/mrs-rules",

  // 2.3 域/IP 解耦分流桶（与 build_mrs_rules.py 的 18 个域名桶 + 11 个互斥 IP 桶严格对齐）
  // 第一阶段仅匹配纯域名 MRS 与零 DNS 残余 classical，避免代理域名过早触发本地 DNS 解析
  domainBuckets: {
    // 阶段 A：局域网豁免
    lan: [
      { id: "lan_direct",         group: "DIRECT" }
    ],

    // 阶段 B：个人高优先级策略与广告/劫持拦截（含统一编译的 Policies/*）
    policy: [
      { id: "policy_customip",    group: "🚩 CustomIP" },
      { id: "policy_direct",      group: "DIRECT" },
      { id: "policy_proxy",       group: "✈️ Overseas" },
      { id: "policy_hktw",        group: "🇨🇳 港澳台" },
      { id: "policy_unban",       group: "DIRECT" },
      { id: "policy_reject",      group: "REJECT" }
    ],

    // 阶段 C：需可切换 IP 属地的国内站点（置于国内直连之前，防被 ChinaDomain/.cn 截胡）
    cnOverride: [
      { id: "cn_ipmodify",        group: "🌎️ IPmodify" }
    ],

    // 阶段 D：国内直连与 Apple（置于海外 QUIC 阻断之前，保障国内 HTTP/3 正常）
    cnDirect: [
      { id: "cn_direct",          group: "DIRECT" },
      { id: "cn_apple",           group: "🔘 Option" }
    ],

    // 阶段 E：海外业务、通用流媒体与下载
    overseas: [
      { id: "overseas_ai",        group: "🚩 CustomIP" },
      { id: "overseas_youtube",   group: "▶️ YouTube" },
      { id: "overseas_google",    group: "🚩 CustomIP" },
      { id: "overseas_bybit",     group: "🇨🇳 港澳台" },
      { id: "overseas_microsoft", group: "🔘 Option" },
      { id: "overseas_game",      group: "🎮 Game" },
      { id: "overseas_proxy",     group: "✈️ Overseas" },
      { id: "overseas_download",  group: "📥 Download" }
    ]
  },

  // 第二阶段：全量跨阶段精确差集后的两两互斥 IP-CIDR MRS 桶（仅纯 IP 或未收录域名落入）
  ipBuckets: [
    { id: "direct",   group: "DIRECT" },
    { id: "reject",   group: "REJECT" },
    { id: "customip", group: "🚩 CustomIP" },
    { id: "overseas", group: "✈️ Overseas" },
    { id: "hktw",     group: "🇨🇳 港澳台" },
    { id: "ipmodify", group: "🌎️ IPmodify" },
    { id: "option",   group: "🔘 Option" },
    { id: "youtube",  group: "▶️ YouTube" },
    { id: "game",     group: "🎮 Game" },
    { id: "download", group: "📥 Download" },
    { id: "cn",       group: "DIRECT", noResolve: true }
  ],

  // 2.4 内联探测屏蔽规则（拦截单栈 IP 探测与前端遥测；ping0.cc 主站走 CustomIP 检测出口）
  probeBlockRules: [
    "AND,((NETWORK,UDP),(DST-PORT,443),(DOMAIN-SUFFIX,ping0.cc)),REJECT",
    "DOMAIN,ipv4.ping0.cc,REJECT",
    "DOMAIN,ipv4.icanhazip.com,REJECT",
    "DOMAIN,ipv4.ip.sb,REJECT",
    "DOMAIN,browser-intake-datadoghq.com,REJECT",
    "DOMAIN,openai.qualtrics.com,REJECT",
    "DOMAIN-SUFFIX,ping0.cc,🚩 CustomIP"
  ],

  // 2.5 通用非代理信息过滤（排除套餐、流量、公告、官网等订阅信息项）
  excludePattern: /剩余|套餐|到期|流量|更新|网址|重置|官网|防失联|过期|群组|频道|订阅|客服|公告|维护|邀请/i,

  // 2.6 国家/地区识别表（同时用于节点打国旗与 region 国家缩写按国过滤展开/反查所属地区组）
  countries: [
    { flag: "🇭🇰", keywords: ["香港", "深港", "沪港", "京港", "港", "Hong Kong"], codes: ["HK"] },
    { flag: "🇹🇼", keywords: ["台湾", "台灣", "台北", "台中", "新北", "彰化", "Taiwan"], codes: ["TW"] },
    { flag: "🇯🇵", keywords: ["日本", "东京", "大阪", "京日", "苏日", "沪日", "上日", "深日", "广日", "川日", "Japan"], codes: ["JP"] },
    { flag: "🇸🇬", keywords: ["新加坡", "狮城", "Singapore"], codes: ["SG"] },
    { flag: "🇺🇸", keywords: ["美国", "美國", "凤凰城", "洛杉矶", "西雅图", "芝加哥", "纽约", "俄勒冈", "弗吉尼亚", "沪美", "United States"], codes: ["US"] },
    { flag: "🇰🇷", keywords: ["韩", "韓", "首尔", "春川", "Korea"], codes: ["KR", "KOR"] },
    { flag: "🇬🇧", keywords: ["英国", "英國", "伦敦", "United Kingdom", "Britain"], codes: ["UK", "GB"] },
    { flag: "🇩🇪", keywords: ["德国", "德國", "法兰克福", "Germany"], codes: ["DE", "GER"] },
    { flag: "🇫🇷", keywords: ["法国", "法國", "巴黎", "France"], codes: ["FR"] },
    { flag: "🇮🇹", keywords: ["意大利", "米兰", "罗马", "Italy"], codes: ["IT"] },
    { flag: "🇳🇱", keywords: ["荷兰", "荷蘭", "阿姆斯特丹", "Netherlands"], codes: ["NL"] },
    { flag: "🇨🇦", keywords: ["加拿大", "温哥华", "多伦多", "蒙特利尔", "Canada"], codes: ["CA"] },
    { flag: "🇦🇺", keywords: ["澳大利亚", "澳洲", "悉尼", "墨尔本", "Australia"], codes: ["AU"] },
    { flag: "🇲🇴", keywords: ["澳门", "澳門", "Macau", "Macao"], codes: ["MO"] },
    { flag: "🇹🇷", keywords: ["土耳其", "伊斯坦布尔", "Turkey", "Türkiye"], codes: ["TR"] },
    { flag: "🇦🇷", keywords: ["阿根廷", "布宜诺斯艾利斯", "Argentina"], codes: ["AR"] },
    { flag: "🇳🇬", keywords: ["尼日利亚", "尼日利亞", "拉各斯", "Nigeria"], codes: ["NG"] },
    { flag: "🇮🇳", keywords: ["印度", "孟买", "新德里", "India"], codes: ["IN"] },
    { flag: "🇧🇷", keywords: ["巴西", "圣保罗", "Brazil"], codes: ["BR"] },
    { flag: "🇵🇭", keywords: ["菲律宾", "菲律賓", "马尼拉", "Philippines"], codes: ["PH"] },
    { flag: "🇪🇬", keywords: ["埃及", "开罗", "Egypt"], codes: ["EG"] },
    { flag: "🇺🇦", keywords: ["乌克兰", "烏克蘭", "基辅", "Ukraine"], codes: ["UA"] },
    { flag: "🇵🇰", keywords: ["巴基斯坦", "Pakistan"], codes: ["PK"] },
    { flag: "🇮🇩", keywords: ["印尼", "印度尼西亚", "雅加达", "Indonesia"], codes: ["ID"] },
    { flag: "🇲🇾", keywords: ["马来西亚", "馬來西亞", "吉隆坡", "Malaysia"], codes: ["MY"] },
    { flag: "🇹🇭", keywords: ["泰国", "泰國", "曼谷", "Thailand"], codes: ["TH"] },
    { flag: "🇻🇳", keywords: ["越南", "胡志明", "河内", "Vietnam"], codes: ["VN"] }
  ],

  // 2.7 低频调优参数（DNS 上游、测速参数与 Sniffer / Fake-IP 跳过域名）
  tuning: {
    urlTest: {
      url: "https://www.gstatic.com/generate_204",
      interval: 300,
      timeout: 5000,
      tolerance: 50,
      expectedStatus: "204",
      autoLazy: true           // 全局 📶 Auto 设为按需探活，避免与主力地区组重复双倍测速
    },
    dns: {
      // 仅用于引导解析域名型上游 DNS，不经手用户域名，零泄露风险；避开已下线的 1.12.12.12 DoT 与移动网络 853 干扰
      defaultNameserver: ["223.5.5.5", "119.29.29.29"],
      // 代理节点域名专用解析：纯 IP DoH 且不带 #DIRECT，规避域名型 DoH 引导回环与客户端片段校验问题
      proxyServerNameserver: [
        "https://223.5.5.5/dns-query",
        "https://223.6.6.6/dns-query"
      ],
      // 阿里使用 IP 直连 DoH 省去引导解析，DNSPod 遵守官方要求使用域名型 DoH
      cnEncrypted: [
        "https://223.5.5.5/dns-query",
        "https://doh.pub/dns-query"
      ],
      // 收缩为 2 路稳定海外 DoH，避免 3 路并发放大请求与静态 IP 触碰
      foreignDoh: [
        "https://1.1.1.1/dns-query",
        "https://8.8.8.8/dns-query"
      ],
      // 未收录域名默认海外 DoH 与规则集拉取优先复用已热态 (lazy: false) 的低延迟隐藏地区自动组，
      // 避免移动网唤醒时触发懒测的 📶 Auto 全量探活卡顿，且绝不触碰静态 IP 或 DIRECT
      defaultForeignGroups: ["auto-hktw", "auto-ea", "auto-us", "📶 Auto"],
      // 仅固定直连组走国内加密 DoH；🌎️ IPmodify 与 🔘 Option 均跟随各自策略组出口
      directGroups: ["DIRECT", "📥 Download"],
      // 额外按策略组指定海外 DoH 出口的域名
      extraForeignPolicy: {
        "+.ping0.cc": "🚩 CustomIP"
      },
      // 显式锁死直连国内加密 DNS 的域名（补齐非 .cn 的微信/QQ 核心域与国产系统探测域，防 MRS 未就绪或漏网时穿透至海外 DoH）
      extraDirectPolicy: [
        "+.cn",
        "+.lan",
        "+.local",
        "localhost",
        "captive.apple.com",
        "+.push.apple.com",
        "+.qq.com",
        "+.wechat.com",
        "+.weixin.com",
        "+.gtimg.com",
        "+.servicewechat.com",
        "+.tenpay.com",
        "+.weixinbridge.com",
        "+.myqcloud.com",
        "connectivitycheck.platform.hicloud.com",
        "+.wifi.huawei.com",
        "connect.rom.miui.com",
        "connectivitycheck.platform.xiaomi.com",
        "conn1.coloros.com",
        "conn2.coloros.com",
        "connectivitycheck.platform.hihonorcloud.com",
        "connectivitycheck.meizu.com"
      ]
    },
    bypassDomains: {
      // Sniffer 与 Fake-IP 共享的局域网、系统连通性探测与 NTP 域名
      shared: [
        "*.lan", "*.local", "*.arpa", "localhost", "localhost.localdomain",
        "router.asus.com", "routerlogin.net", "captive.apple.com",
        "+.push.apple.com",
        "msftconnecttest.com", "www.msftconnecttest.com", "+.msftncsi.com",
        "connectivitycheck.gstatic.com", "connectivitycheck.android.com",
        "clients3.google.com", "clients4.google.com", "android.clients.google.com",
        "time.*", "ntp.*", "+.market.xiaomi.com", "localhost.ptlogin2.qq.com",
        "+._dns-sd._udp.*", "+._services._dns-sd._udp.*"
      ],
      // 仅 Sniffer 跳过（ECH 外层 SNI 与 Apple/iCloud 保持 Fake-IP 以支持 🔘 Option 动态切换）
      snifferOnly: [
        "cloudflare-ech.com",
        "+.icloud.com",
        "+.apple.com"
      ],
      // 仅 Fake-IP 返回真实 IP（国产手机探测、运营商一键认证、网银支付及微信/QQ 核心域，防移动切网 Fake-IP 假死）
      fakeIpOnly: [
        "dns.msftncsi.com", "clients1.google.com", "play.googleapis.com", "+.cn",
        "connectivitycheck.platform.hicloud.com", "+.wifi.huawei.com",
        "connectivitycheck.samsung.com", "connect.rom.miui.com",
        "connectivitycheck.platform.xiaomi.com", "conn1.coloros.com", "conn2.coloros.com",
        "connectivitycheck.platform.hihonorcloud.com", "connectivitycheck.meizu.com",
        "wifi.vivo.com.cn", "noisyfox.cn",
        "+.cmpassport.com", "+.10010.com", "open.e.189.cn", "opencloud.wostore.cn",
        "id.mail.wo.cn", "mdn.open.wo.cn", "hmrz.wo.cn", "enrichgw.10010.com",
        "+.cmbchina.com", "+.ccb.com", "+.bankcomm.com", "+.bocomcc.com",
        "+.pingan.com.cn", "+.alipay.com", "+.alipayobjects.com", "id6.me",
        "+.qq.com", "+.wechat.com", "+.weixin.com", "+.gtimg.com",
        "+.servicewechat.com", "+.tenpay.com", "+.weixinbridge.com", "+.myqcloud.com"
      ]
    }
  }
};


// =========================================================================
// [3] 内部协议常量与主执行流水线
// =========================================================================
const INTERNAL = {
  // Merge.yaml 临时注入键（读取后立即清除，避免 Mihomo 报未知字段）
  mergeKeys: {
    staticProxies: "static-proxies",
    legacyStaticProxy: "static-proxy",
    maxStaticNodes: "max-static-nodes",
    maxRegionFallbackNodes: "max-region-fallback-nodes",
    currentAirport: "current-airport",
    windowListeners: "window-listeners",
    windowListenersEnable: "window-listeners-enable"
  },
  // 与外部测速脚本约定的命名协议，请勿随意改动（v4.0 起按静态 IP 隔离前置选择器支持跨 IP 并行）
  names: {
    staticGroupPrefix: "🏠 静态 · ",
    probeGroupPrefix: "🧪 测速前置|",
    probeProxyPrefix: "🧪 静态测速探针|",
    profileMarkerPrefix: "🧪 订阅标识|"
  },
  serverPlaceholders: ["", "1.2.3.4", "example.com", "服务器IP或域名"]
};

let compiledCountriesCache = null;

function main(config, profileName = "") {
  if (!config || !Array.isArray(config.proxies) || config.proxies.length === 0) {
    return config;
  }

  // 1. 基础连接参数与域名嗅探
  applyBaseSettings(config);

  // 2. 提取 Merge / 远程注入覆写参数并规范化静态代理清单
  const overrides = extractMergeOverrides(config, profileName);
  const staticEntries = prepareStaticEntries(overrides.rawStaticList);

  // 3. 节点国旗标注、单遍分桶地区归类与 region 国家/地区缩写映射
  const regions = tagAndGroupRegions(config.proxies);

  // 4. 生成多静态 IP 链式代理节点与独立隐藏测速探针
  const staticChains = buildStaticChains(config, staticEntries, {
    ...regions,
    maxStaticNodes: overrides.maxStaticNodes,
    maxRegionFallbackNodes: overrides.maxRegionFallbackNodes,
    airportHint: overrides.airportHint
  });

  // 5. 构建策略组（同步透传客户端真实订阅名，供测速脚本识别单/聚合订阅）
  const cleanProfileName = sanitizeProfileMarker(profileName);
  buildProxyGroups(config, regions, staticChains, cleanProfileName);

  // 6. 构建多窗口独立入站监听端口
  buildWindowListeners(config, overrides.rawWindowListeners, overrides.windowListenersEnable);

  // 7. 构建 MRS 规则集、域/IP 两阶段分流与防泄露加密 DNS
  buildRulesAndDns(config);

  return config;
}


// =========================================================================
// [4] 阶段实现与工具函数
// =========================================================================

// --- 阶段 1：基础连接参数与 Sniffer ---------------------------------------
function applyBaseSettings(config) {
  config["tcp-concurrent"] = true;    // 并发拨号多 IP 解析结果，取最先建连者
  config["unified-delay"] = true;     // 统一握手延迟算法，使不同协议延迟可比
  config["keep-alive-interval"] = 15; // TCP Keep-Alive 探测间隔（秒）
  config["keep-alive-idle"] = 300;    // 空闲 300 秒后启用保活探测

  config.profile = {
    ...(config.profile || {}),
    "store-selected": true,           // 持久化策略组手动选中状态
    "store-fake-ip": true             // 持久化 Fake-IP 映射缓存
  };

  // 仅明文 HTTP 覆写目标地址；TLS/QUIC 仅提取 SNI 用于分流，避免改写目标 IP 引发证书或风控异常
  const { shared, snifferOnly } = USER_CONFIG.tuning.bypassDomains;
  config.sniffer = {
    enable: true,
    "override-destination": false,
    sniff: {
      HTTP: { ports: [80, "8080-8090"], "override-destination": true },
      TLS:  { ports: [443, 8443], "override-destination": false },
      QUIC: { ports: [443, 8443], "override-destination": false }
    },
    "skip-domain": [...shared, ...snifferOnly]
  };
}

// --- 阶段 2：合并远程注入与 Merge 覆写、清理临时键并规范化静态代理 ----------
function resolveEffectiveStaticConfig() {
  const base = { ...STATIC_CONFIG };
  if (
    !REMOTE_STATIC_CONFIG ||
    typeof REMOTE_STATIC_CONFIG !== "object" ||
    Array.isArray(REMOTE_STATIC_CONFIG)
  ) {
    return base;
  }

  const remote = REMOTE_STATIC_CONFIG;
  const keys = INTERNAL.mergeKeys;
  const hasRemote = (k) => Object.prototype.hasOwnProperty.call(remote, k);
  const pick = (camelKey, kebabKey) => {
    if (hasRemote(camelKey)) return [true, remote[camelKey]];
    if (hasRemote(kebabKey)) return [true, remote[kebabKey]];
    return [false, undefined];
  };

  const [hasMax, maxVal] = pick("maxStaticNodes", keys.maxStaticNodes);
  if (hasMax) base.maxStaticNodes = maxVal;

  const [hasMaxFallback, maxFallbackVal] = pick("maxRegionFallbackNodes", keys.maxRegionFallbackNodes);
  if (hasMaxFallback) base.maxRegionFallbackNodes = maxFallbackVal;

  const [hasAirport, airportVal] = pick("currentAirport", keys.currentAirport);
  if (hasAirport) base.currentAirport = airportVal;

  // 远程显式传入 staticProxies 但置空/null 时视作清空，不回退脚本默认模板
  const [hasProxies, proxiesVal] = pick("staticProxies", keys.staticProxies);
  if (hasProxies) {
    base.staticProxies = Array.isArray(proxiesVal) ? proxiesVal : [];
  } else if (hasRemote(keys.legacyStaticProxy) && remote[keys.legacyStaticProxy]) {
    const legacy = remote[keys.legacyStaticProxy];
    base.staticProxies = Array.isArray(legacy) ? legacy : [legacy];
  }

  const [hasEnable, enableVal] = pick("windowListenersEnable", keys.windowListenersEnable);
  if (hasEnable) base.windowListenersEnable = enableVal;

  const [hasListeners, listenersVal] = pick("windowListeners", keys.windowListeners);
  if (hasListeners) {
    base.windowListeners = Array.isArray(listenersVal) ? listenersVal : [];
  }

  return base;
}

function extractMergeOverrides(config, profileName) {
  const keys = INTERNAL.mergeKeys;
  const has = (k) => Object.prototype.hasOwnProperty.call(config, k);
  const fallback = resolveEffectiveStaticConfig();

  let rawStaticList = [];
  if (has(keys.staticProxies) && Array.isArray(config[keys.staticProxies])) {
    rawStaticList = config[keys.staticProxies];
  } else if (has(keys.legacyStaticProxy) && config[keys.legacyStaticProxy]) {
    const legacy = config[keys.legacyStaticProxy];
    rawStaticList = Array.isArray(legacy) ? legacy : [legacy];
  } else if (Array.isArray(fallback.staticProxies)) {
    rawStaticList = fallback.staticProxies;
  }

  // 总开关为 false 或留空 (null / "") 均视作关闭
  const rawListenersEnable = has(keys.windowListenersEnable)
    ? config[keys.windowListenersEnable]
    : fallback.windowListenersEnable;
  const windowListenersEnable = typeof rawListenersEnable === "string"
    ? rawListenersEnable.trim().toLowerCase() === "true"
    : Boolean(rawListenersEnable);

  // Merge 中出现该键但留空 (null) 时视作显式清空，不回退远程注入或脚本内置列表
  const rawWindowListeners = has(keys.windowListeners)
    ? (Array.isArray(config[keys.windowListeners]) ? config[keys.windowListeners] : [])
    : (Array.isArray(fallback.windowListeners) ? fallback.windowListeners : []);

  const rawMaxNodes = config[keys.maxStaticNodes];
  const rawMaxFallbackNodes = config[keys.maxRegionFallbackNodes];
  const rawCurrentAirport = config[keys.currentAirport];

  Object.values(keys).forEach(k => delete config[k]);

  const parsedMaxNodes = Number(rawMaxNodes !== undefined ? rawMaxNodes : fallback.maxStaticNodes);
  const maxStaticNodes = Number.isInteger(parsedMaxNodes) && parsedMaxNodes > 0 ? parsedMaxNodes : 15;

  // 留空或未填时回退默认值 25；显式设为 0 表示仅挂地区组兜底，不展开单节点
  const effectiveMaxFallback =
    rawMaxFallbackNodes !== undefined && rawMaxFallbackNodes !== null && String(rawMaxFallbackNodes).trim() !== ""
      ? rawMaxFallbackNodes
      : fallback.maxRegionFallbackNodes;
  const parsedMaxFallback =
    effectiveMaxFallback !== undefined && effectiveMaxFallback !== null && String(effectiveMaxFallback).trim() !== ""
      ? Number(effectiveMaxFallback)
      : NaN;
  const maxRegionFallbackNodes =
    Number.isInteger(parsedMaxFallback) && parsedMaxFallback >= 0 ? parsedMaxFallback : 25;

  const airportHint = String(
    rawCurrentAirport !== undefined && String(rawCurrentAirport).trim() !== ""
      ? rawCurrentAirport
      : (fallback.currentAirport || profileName || "")
  ).trim();

  return {
    rawStaticList,
    maxStaticNodes,
    maxRegionFallbackNodes,
    airportHint,
    windowListenersEnable,
    rawWindowListeners
  };
}

function prepareStaticEntries(rawStaticList) {
  const validStaticRaw = rawStaticList.map(normalizeStaticNode).filter(isValidStaticNode);

  // 独立 IP 直接沿用 host:port 作为数据库键（兼容旧库且改名不丢历史）；共享网关再附加 username 哈希
  const hostPortCounts = new Map();
  validStaticRaw.forEach(node => {
    const hp = formatHostPort(node);
    hostPortCounts.set(hp, (hostPortCounts.get(hp) || 0) + 1);
  });

  const usedDisplayNames = new Set();
  const usedStorageKeys = new Set();

  return validStaticRaw.map((node, idx) => {
    const baseName = String(node.name ?? "").replace(/\|/g, "-").trim() || `静态${idx + 1}`;
    const displayName = ensureUnique(baseName, usedDisplayNames, " ");

    const hp = formatHostPort(node);
    let baseStorageKey = hp;
    if ((hostPortCounts.get(hp) || 0) > 1) {
      const discriminator = String(node.username ?? "").trim() || displayName;
      baseStorageKey = `${hp}@${fnv1aHex(discriminator)}`;
    }
    const storageKey = ensureUnique(baseStorageKey, usedStorageKeys, "-");

    return {
      raw: node,
      displayName,
      storageKey,
      groupName: `${INTERNAL.names.staticGroupPrefix}${displayName}`,
      // 每个静态 IP 独享隐藏前置选择器，支持跨 IP 并行测速且单 IP 严格并发=1
      probeGroupName: `${INTERNAL.names.probeGroupPrefix}${storageKey}`,
      // 探针名编码「显示名|存储键」，供外部测速脚本获取可读名与稳定主键
      probeProxyName: `${INTERNAL.names.probeProxyPrefix}${displayName}|${storageKey}`
    };
  });
}

// --- 阶段 3：预编译正则打国旗、O(N) 单遍分桶地区归类与 region 映射 -----------
function getCompiledCountries() {
  if (compiledCountriesCache) return compiledCountriesCache;
  compiledCountriesCache = USER_CONFIG.countries.map(item => ({
    flag: item.flag,
    keywordRegex: item.keywords.length > 0
      ? new RegExp(item.keywords.map(escapeRegex).join("|"), "i")
      : null,
    // 一次性预编译词边界与流量单位排除正则，避免在节点循环内重复构造 RegExp
    codeMatchers: (item.codes || []).map(code => {
      const escaped = escapeRegex(code);
      return {
        unitRe: new RegExp(`\\d+\\s*${escaped}(?=$|[^A-Za-z])`, "i"),
        boundRe: new RegExp(`(?:^|[^A-Za-z0-9])${escaped}(?=$|[^A-Za-z])`, "i")
      };
    })
  }));
  return compiledCountriesCache;
}

function tagAndGroupRegions(proxies) {
  const compiledCountries = getCompiledCountries();
  const seenBaseNames = new Set();
  const baseProxyNames = [];
  const validNormalNames = [];

  // 1) 单遍完成节点补旗、去重与信息节点过滤
  for (let i = 0; i < proxies.length; i++) {
    const proxy = proxies[i];
    if (!proxy || typeof proxy.name !== "string" || !proxy.name) continue;

    let name = proxy.name;
    // 已有明确国旗的节点跳过关键词补标，防止「🇺🇸 深港IPLC-洛杉矶」因入口关键词被贴双国旗跨区误归类
    if (!FLAG_REGEX.test(name)) {
      for (let j = 0; j < compiledCountries.length; j++) {
        const entry = compiledCountries[j];
        const matchedKeyword = entry.keywordRegex && entry.keywordRegex.test(name);
        const matchedCode = !matchedKeyword && entry.codeMatchers.some(
          m => !m.unitRe.test(name) && m.boundRe.test(name)
        );
        if (matchedKeyword || matchedCode) {
          name = `${entry.flag} ${name}`;
          proxy.name = name;
          break;
        }
      }
    }

    if (seenBaseNames.has(name)) continue;
    seenBaseNames.add(name);
    baseProxyNames.push(name);
    if (!USER_CONFIG.excludePattern.test(name)) {
      validNormalNames.push(name);
    }
  }

  // 2) 建立国旗 -> 地区 ID 映射，并用 1 遍 O(N) 循环同时完成国家分桶与地区分组
  const flagToRegionId = new Map();
  const regionNodesById = new Map();
  USER_CONFIG.regionGroups.forEach(group => {
    regionNodesById.set(group.id, []);
    group.flags.forEach(flag => flagToRegionId.set(flag, group.id));
  });
  const otherNodes = [];
  const nodesByFlag = new Map();

  for (let i = 0; i < validNormalNames.length; i++) {
    const name = validNormalNames[i];
    const flags = name.match(FLAG_GLOBAL_REGEX);
    if (!flags) {
      otherNodes.push(name);
      continue;
    }

    const seenFlags = new Set();
    const matchedRegionIds = new Set();
    for (let j = 0; j < flags.length; j++) {
      const flag = flags[j];
      if (seenFlags.has(flag)) continue;
      seenFlags.add(flag);

      let flagList = nodesByFlag.get(flag);
      if (!flagList) {
        flagList = [];
        nodesByFlag.set(flag, flagList);
      }
      flagList.push(name);

      const rid = flagToRegionId.get(flag);
      if (rid !== undefined) matchedRegionIds.add(rid);
    }

    if (matchedRegionIds.size === 0) {
      otherNodes.push(name);
    } else {
      matchedRegionIds.forEach(rid => regionNodesById.get(rid).push(name));
    }
  }

  const resolvedRegionGroups = USER_CONFIG.regionGroups.map(group => ({
    id: group.id,
    name: group.name,
    auto: group.auto,
    lazy: Boolean(group.lazy),
    flags: group.flags,
    aliases: group.aliases || [],
    nodes: regionNodesById.get(group.id)
  }));

  resolvedRegionGroups.push({
    id: USER_CONFIG.otherRegionGroup.id,
    name: USER_CONFIG.otherRegionGroup.name,
    auto: USER_CONFIG.otherRegionGroup.auto,
    lazy: Boolean(USER_CONFIG.otherRegionGroup.lazy),
    flags: [],
    aliases: USER_CONFIG.otherRegionGroup.aliases || [],
    nodes: otherNodes
  });

  // 仅保留非空地区组，避免面板出现空组
  const activeRegionGroups = resolvedRegionGroups.filter(g => g.nodes.length > 0);
  const activeRegionById = new Map(activeRegionGroups.map(g => [g.id, g]));

  // 3) 地区策略组映射：缩写 (JPKRSG/EU/HKTW) 或旧版数字编号 (1-6) -> 展开整个地区策略组节点
  const regionGroupTokenToId = new Map();
  resolvedRegionGroups.forEach(g => {
    regionGroupTokenToId.set(String(g.id), g.id);
    g.aliases.forEach(alias => regionGroupTokenToId.set(String(alias).toUpperCase(), g.id));
  });

  // 4) 国家 ISO 缩写映射：直接 O(1) 引用已分桶的 nodesByFlag，消除重复全量扫描
  const countryCodeToEntry = new Map();
  USER_CONFIG.countries.forEach(c => {
    const regionId = flagToRegionId.get(c.flag) || USER_CONFIG.otherRegionGroup.id;
    const countryNodes = nodesByFlag.get(c.flag) || [];
    (c.codes || []).forEach(code => {
      const up = String(code).toUpperCase();
      if (!countryCodeToEntry.has(up)) {
        countryCodeToEntry.set(up, { flag: c.flag, regionId, nodes: countryNodes });
      }
    });
  });

  // 同时返回：兜底地区策略组列表 (groups) 与按国家/地区粒度解析后的待展开节点列表 (nodes)
  const resolveRegionFallback = (regionValue) => {
    if (regionValue === undefined || regionValue === null || regionValue === "") {
      return { groups: [], nodes: [] };
    }
    const rawTokens = Array.isArray(regionValue)
      ? regionValue
      : String(regionValue).split(/[,，\s/|]+/);

    const seenGroupIds = new Set();
    const groups = [];
    const seenNodes = new Set();
    const nodes = [];

    const addGroupById = (id) => {
      if (!id || seenGroupIds.has(id)) return;
      const group = activeRegionById.get(id);
      if (group) {
        seenGroupIds.add(id);
        groups.push(group);
      }
    };

    const addNodes = (list) => {
      for (let i = 0; i < list.length; i++) {
        const n = list[i];
        if (!seenNodes.has(n)) {
          seenNodes.add(n);
          nodes.push(n);
        }
      }
    };

    rawTokens.forEach(raw => {
      const token = String(raw ?? "").trim().toUpperCase();
      if (!token) return;

      // 优先命中细粒度国家缩写，未命中再回退匹配地区策略组缩写/数字
      if (countryCodeToEntry.has(token)) {
        const entry = countryCodeToEntry.get(token);
        addGroupById(entry.regionId);
        addNodes(entry.nodes);
        return;
      }

      if (regionGroupTokenToId.has(token)) {
        const id = regionGroupTokenToId.get(token);
        addGroupById(id);
        const group = activeRegionById.get(id);
        if (group) addNodes(group.nodes);
      }
    });

    return { groups, nodes };
  };

  return {
    baseProxyNames,
    validNormalNames,
    activeRegionGroups,
    allRegionGroupNames: activeRegionGroups.map(g => g.name),
    resolveRegionFallback
  };
}

// --- 阶段 4：构建多静态 IP 链式代理节点 (dialer-proxy) 与独立隐藏探针 --------
function buildStaticChains(config, staticEntries, ctx) {
  const {
    baseProxyNames,
    validNormalNames,
    resolveRegionFallback,
    maxStaticNodes,
    maxRegionFallbackNodes,
    airportHint
  } = ctx;

  const existingProxyNames = new Set(baseProxyNames);
  const validSet = new Set(validNormalNames);

  // 构建「国旗::核心名」索引，供聚合切回单机场订阅时的去前缀回退匹配使用
  const liveKeyMap = new Map();
  validNormalNames.forEach(nodeName => {
    const key = buildCoreKey(nodeName, nodeName);
    if (!liveKeyMap.has(key)) liveKeyMap.set(key, nodeName);
  });

  const pushUniqueProxy = (proxyObj) => {
    if (existingProxyNames.has(proxyObj.name)) return false;
    existingProxyNames.add(proxyObj.name);
    config.proxies.push(proxyObj);
    return true;
  };

  const staticProxyGroups = [];
  const probeGroupNames = [];

  if (validNormalNames.length > 0) {
    staticEntries.forEach(entry => {
      // 继承协议连接参数，剔除辅助元数据及可能误填的 name / dialer-proxy
      const {
        name: _n,
        endpoint: _ep,
        "dialer-proxy": _dp,
        region: _r,
        regions: _rs,
        nodes: _nodes,
        ...staticTemplate
      } = entry.raw;
      if (staticTemplate.username === "") delete staticTemplate.username;
      if (staticTemplate.password === "") delete staticTemplate.password;

      // 1) 专属隐藏测速探针，指向当前静态 IP 独享的隐藏前置选择器
      if (pushUniqueProxy({
        ...staticTemplate,
        name: entry.probeProxyName,
        "dialer-proxy": entry.probeGroupName
      })) {
        probeGroupNames.push(entry.probeGroupName);
      }

      const groupChainNames = [];
      const chainPrefix = `🔗 ${entry.displayName} · `;
      const regionFallback = resolveRegionFallback(entry.raw.region ?? entry.raw.regions);

      // 2) 达标节点池命中时截取前 maxStaticNodes 个直连具体机场节点；
      //    若对当前机场 0 命中且配置了 region，则按国家/地区粒度展开单节点链路（受 maxRegionFallbackNodes 封顶）
      const matchedNodes = matchPinnedNodes(entry.raw.nodes, validSet, liveKeyMap, airportHint)
        .slice(0, maxStaticNodes);
      const candidateNodes = matchedNodes.length > 0
        ? matchedNodes
        : regionFallback.nodes.slice(0, maxRegionFallbackNodes);

      candidateNodes.forEach(nodeName => {
        const chainName = `${chainPrefix}${nodeName}`;
        if (pushUniqueProxy({ ...staticTemplate, name: chainName, "dialer-proxy": nodeName })) {
          groupChainNames.push(chainName);
        }
      });

      // 3) 底部始终挂载 region 对应地区策略组作为未测速过渡与全挂兜底
      regionFallback.groups.forEach(rg => {
        const chainName = `${chainPrefix}${rg.name}`;
        if (pushUniqueProxy({ ...staticTemplate, name: chainName, "dialer-proxy": rg.name })) {
          groupChainNames.push(chainName);
        }
      });

      // 4) 极端防呆：nodes 与 region 均未命中时补 1 条 📶 Auto 防止空组报错
      if (groupChainNames.length === 0) {
        const autoFallbackName = `${chainPrefix}📶 Auto`;
        if (pushUniqueProxy({ ...staticTemplate, name: autoFallbackName, "dialer-proxy": "📶 Auto" })) {
          groupChainNames.push(autoFallbackName);
        }
      }

      if (groupChainNames.length > 0) {
        staticProxyGroups.push({
          name: entry.groupName,
          type: "select",
          proxies: groupChainNames
        });
      }
    });
  }

  return { staticProxyGroups, probeGroupNames };
}

// --- 阶段 5：构建策略组 (proxy-groups) ------------------------------------
function buildProxyGroups(config, regions, staticChains, cleanProfileName) {
  const { validNormalNames, activeRegionGroups, allRegionGroupNames } = regions;
  const { staticProxyGroups, probeGroupNames } = staticChains;
  const staticGroupNames = staticProxyGroups.map(g => g.name);
  const ut = USER_CONFIG.tuning.urlTest;

  // 地区与全局自动测速组仅测机场节点（不触及静态 IP），冷门地区与全局组按需懒测
  const createUrlTestGroup = (name, nodeList, hidden = false, lazy = true) => ({
    name,
    type: "url-test",
    url: ut.url,
    interval: ut.interval,
    timeout: ut.timeout,
    tolerance: ut.tolerance,
    lazy,
    "expected-status": ut.expectedStatus,
    ...(hidden ? { hidden: true } : {}),
    proxies: nodeList.length > 0 ? nodeList : ["DIRECT"]
  });

  config["proxy-groups"] = [
    // 高风控 / AI / Google 专用出口（静态 IP 置顶）
    {
      name: "🚩 CustomIP",
      type: "select",
      proxies: [...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },

    // 各静态 IP 独立手动组（纯 select，无后台自动探活防触发静态 IP 风控）
    ...staticProxyGroups,

    // 非空地区手动选择组（首项挂载对应隐藏自动测速组）
    ...activeRegionGroups.map(g => ({
      name: g.name,
      type: "select",
      proxies: [g.auto, ...g.nodes, "DIRECT"]
    })),

    // 常规海外与专项策略组
    {
      name: "✈️ Overseas",
      type: "select",
      proxies: ["🚩 CustomIP", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "▶️ YouTube",
      type: "select",
      proxies: ["🚩 CustomIP", "✈️ Overseas", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "🌎️ IPmodify",
      type: "select",
      proxies: ["DIRECT", "✈️ Overseas", "🚩 CustomIP", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "🔘 Option",
      type: "select",
      proxies: ["DIRECT", "✈️ Overseas", "🚩 CustomIP", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "🎮 Game",
      type: "select",
      proxies: ["✈️ Overseas", "DIRECT", "🚩 CustomIP", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "📥 Download",
      type: "select",
      proxies: ["DIRECT", "✈️ Overseas", ...allRegionGroupNames, "📶 Auto"]
    },
    {
      name: "♾️ Final",
      type: "select",
      proxies: ["✈️ Overseas", "DIRECT", "🚩 CustomIP", ...staticGroupNames, ...allRegionGroupNames, "📶 Auto"]
    },

    // 全局按需自动测速组与各地区后台隐藏自动测速组（主力三区保持热态，其余按需懒测）
    createUrlTestGroup("📶 Auto", validNormalNames, false, ut.autoLazy),
    ...activeRegionGroups.map(g => createUrlTestGroup(g.auto, g.nodes, true, g.lazy)),

    // 各静态 IP 独立隐藏测速前置选择器（仅外部测速脚本通过 REST API 调度）
    ...(validNormalNames.length > 0
      ? probeGroupNames.map(groupName => ({
          name: groupName,
          type: "select",
          hidden: true,
          proxies: validNormalNames
        }))
      : []),

    // 隐藏订阅标识组（向外部测速脚本透传客户端当前真实订阅名，零网络开销）
    ...(cleanProfileName ? [{
      name: `${INTERNAL.names.profileMarkerPrefix}${cleanProfileName}`,
      type: "select",
      hidden: true,
      proxies: ["DIRECT"]
    }] : [])
  ];
}

// --- 阶段 6：构建多窗口独立入站监听端口 (listeners) ------------------------
function buildWindowListeners(config, rawWindowListeners, enabled) {
  if (!enabled || rawWindowListeners.length === 0) return;

  // 仅允许绑定当前存在的策略组或节点，防切换订阅/停用静态 IP 时引发内核校验报错
  const validTargets = new Set([
    "DIRECT",
    ...config["proxy-groups"].map(g => g.name),
    ...config.proxies.map(p => p.name)
  ]);

  const existingListeners = Array.isArray(config.listeners) ? [...config.listeners] : [];
  const topLevelPorts = ["port", "socks-port", "mixed-port", "redir-port", "tproxy-port"]
    .map(k => Number(config[k]))
    .filter(p => Number.isInteger(p) && p >= 1 && p <= 65535);

  const usedPorts = new Set([
    ...topLevelPorts,
    ...existingListeners.map(l => Number(l && l.port)).filter(Boolean)
  ]);
  const usedListenerNames = new Set(existingListeners.map(l => l && l.name).filter(Boolean));

  rawWindowListeners.forEach((item, idx) => {
    if (!item || typeof item !== "object") return;
    if (
      item.enable === false ||
      (typeof item.enable === "string" && item.enable.trim().toLowerCase() === "false")
    ) {
      return;
    }
    if (item.port === "" || item.port === null || item.port === undefined) return;

    const port = Number(item.port);
    const targetProxy = String(item.proxy ?? "").trim();
    if (!Number.isInteger(port) || port < 1 || port > 65535) return;
    if (usedPorts.has(port) || !targetProxy || !validTargets.has(targetProxy)) return;

    const baseName = String(item.name ?? "").trim() || `window-${port}-${idx + 1}`;
    const listenerName = ensureUnique(baseName, usedListenerNames, "-");
    usedPorts.add(port);

    const listenerType = normalizeListenerType(item.type);
    const listenerObj = {
      name: listenerName,
      type: listenerType,
      port: String(port),
      listen: String(item.listen ?? "").trim() || "127.0.0.1",
      proxy: targetProxy
    };
    if (listenerType !== "http") {
      listenerObj.udp = Boolean(item.udp);
    }

    existingListeners.push(listenerObj);
  });

  if (existingListeners.length > 0) {
    config.listeners = existingListeners;
  }
}

// --- 阶段 7：构建 MRS 规则集、域/IP 两阶段分流与防泄露加密 DNS ---------------
function buildRulesAndDns(config) {
  const { domainBuckets, ipBuckets, probeBlockRules } = USER_CONFIG;
  const dnsCfg = USER_CONFIG.tuning.dns;
  const baseUrl = String(USER_CONFIG.mrsBaseUrl).replace(/\/+$/, "");
  const allDomainBuckets = Object.values(domainBuckets).flat();
  const ruleProviders = {};

  // 校验目标策略组是否存在，防止当前订阅缺少某地区节点（如港澳台）时引发内核校验失败
  const validTargets = new Set([
    "DIRECT",
    "REJECT",
    ...(Array.isArray(config["proxy-groups"]) ? config["proxy-groups"].map(g => g.name) : [])
  ]);
  const defaultFallback = validTargets.has("✈️ Overseas") ? "✈️ Overseas" : "DIRECT";

  // 优先选用已保持热态 (lazy: false) 的低延迟隐藏地区自动组承担默认海外 DoH 与规则集拉取，
  // 避免移动网唤醒时触发懒测的 📶 Auto 全量节点探活，且绝不触碰静态 IP 或 DIRECT
  const foreignGroupCandidates = Array.isArray(dnsCfg.defaultForeignGroups)
    ? dnsCfg.defaultForeignGroups
    : [dnsCfg.defaultForeignGroup].filter(Boolean);
  const defaultForeignGroup =
    foreignGroupCandidates.find(g => validTargets.has(g)) || defaultFallback;

  const makeProvider = (behavior, format, path, url) => ({
    type: "http",
    behavior,
    format,
    path,
    url,
    interval: 86400,
    "size-limit": 33554432,
    proxy: defaultForeignGroup
  });

  // 1) 注册 18 组预编译域名 MRS 与零 DNS 残余 classical
  allDomainBuckets.forEach(item => {
    const domKey = `mrs_dom_${item.id}`;
    const clsKey = `mrs_cls_${item.id}`;
    ruleProviders[domKey] = makeProvider(
      "domain",
      "mrs",
      `./rules/${domKey}.mrs`,
      `${baseUrl}/domain/${item.id}.mrs`
    );
    ruleProviders[clsKey] = makeProvider(
      "classical",
      "text",
      `./rules/${clsKey}.list`,
      `${baseUrl}/classical/${item.id}.list`
    );
  });

  // 2) 注册零 DNS 海外 QUIC 拦截域名树（覆盖纯海外代理域名，瞬时阻断 UDP 443 回退 TCP）
  ruleProviders.mrs_dom_overseas_quic = makeProvider(
    "domain",
    "mrs",
    "./rules/mrs_dom_overseas_quic.mrs",
    `${baseUrl}/domain/overseas_quic.mrs`
  );

  // 3) 注册 11 组跨阶段两两互斥 IP-CIDR MRS
  ipBuckets.forEach(item => {
    const ipKey = `mrs_ip_${item.id}`;
    ruleProviders[ipKey] = makeProvider(
      "ipcidr",
      "mrs",
      `./rules/${ipKey}.mrs`,
      `${baseUrl}/ip/${item.id}.mrs`
    );
  });

  config["rule-providers"] = ruleProviders;

  const resolveRuleGroup = item => {
    if (validTargets.has(item.group)) return item.group;
    if (item.fallback && validTargets.has(item.fallback)) return item.fallback;
    return defaultFallback;
  };

  const toDomainPhaseLines = list => list.flatMap(item => {
    const targetGroup = resolveRuleGroup(item);
    return [
      `RULE-SET,mrs_dom_${item.id},${targetGroup}`,
      `RULE-SET,mrs_cls_${item.id},${targetGroup}`
    ];
  });

  const toIpPhaseLines = list => list.map(item => {
    const targetGroup = resolveRuleGroup(item);
    return item.noResolve
      ? `RULE-SET,mrs_ip_${item.id},${targetGroup},no-resolve`
      : `RULE-SET,mrs_ip_${item.id},${targetGroup}`;
  });

  // 两阶段规则流水线：
  //   阶段 1（零本地 DNS）：局域网/NTP -> 探测屏蔽 -> 全部五阶段纯域名 MRS 与零 DNS 残余规则 -> 零 DNS 海外 QUIC 阻断
  //   阶段 2（IP 与兜底）：长尾非国内 QUIC 阻断 -> 互斥 IP-CIDR MRS -> GEOIP,CN -> MATCH
  config.rules = [
    "GEOIP,LAN,DIRECT,no-resolve",
    "AND,((NETWORK,UDP),(DST-PORT,123)),DIRECT",
    ...toDomainPhaseLines(domainBuckets.lan),
    ...probeBlockRules,
    ...toDomainPhaseLines(domainBuckets.policy),
    ...toDomainPhaseLines(domainBuckets.cnOverride),
    ...toDomainPhaseLines(domainBuckets.cnDirect),
    "DOMAIN-SUFFIX,cn,DIRECT",
    // 已知纯海外代理域名零 DNS 瞬时阻断 UDP 443，不触发本地解析
    "AND,((NETWORK,UDP),(DST-PORT,443),(RULE-SET,mrs_dom_overseas_quic)),REJECT",
    ...toDomainPhaseLines(domainBuckets.overseas),
    // 未收录长尾海外域名的 UDP 443 回退至 GEOIP,CN 阻断；普通 TCP 在 NETWORK,UDP 处直接短路
    "AND,((NETWORK,UDP),(DST-PORT,443),(NOT,((GEOIP,CN)))),REJECT",
    ...toIpPhaseLines(ipBuckets),
    "GEOIP,CN,DIRECT",
    "MATCH,♾️ Final"
  ];

  // 防污染与防泄露分域加密 DNS：
  //   - 未收录域名默认走经代理的海外 DoH，不触碰国内公共 DNS
  //   - 已知国内域名与 .cn 显式走国内加密 DoH (#DIRECT)
  //   - 🌎️ IPmodify、🔘 Option 及所有海外策略组均通过 #策略组名 随出口同步跟随
  const directDnsGroups = new Set(dnsCfg.directGroups);
  const cnEncryptedDirect = dnsCfg.cnEncrypted.map(url => `${url}#DIRECT`);
  const foreignDohViaGroup = groupName => dnsCfg.foreignDoh.map(url => `${url}#${groupName}`);

  const nameserverPolicy = {};
  dnsCfg.extraDirectPolicy.forEach(domain => {
    nameserverPolicy[domain] = cnEncryptedDirect;
  });
  Object.entries(dnsCfg.extraForeignPolicy).forEach(([domain, group]) => {
    const targetGroup = validTargets.has(group) ? group : defaultFallback;
    nameserverPolicy[domain] = foreignDohViaGroup(targetGroup);
  });
  allDomainBuckets.forEach(item => {
    const targetGroup = resolveRuleGroup(item);
    if (targetGroup === "REJECT") return;
    nameserverPolicy[`rule-set:mrs_dom_${item.id}`] = directDnsGroups.has(targetGroup)
      ? cnEncryptedDirect
      : foreignDohViaGroup(targetGroup);
  });

  const prevDns = config.dns && typeof config.dns === "object" ? config.dns : {};
  const hasPrevProxyDns =
    Array.isArray(prevDns["proxy-server-nameserver"]) &&
    prevDns["proxy-server-nameserver"].length > 0;
  const { shared, fakeIpOnly } = USER_CONFIG.tuning.bypassDomains;
  config.dns = {
    ...prevDns,
    enable: true,
    "cache-algorithm": "arc",
    "enhanced-mode": "fake-ip",
    "fake-ip-range": "198.18.0.1/16",
    "fake-ip-filter-mode": "blacklist",
    "prefer-h3": false,                          // 配合 respect-rules 关闭 DoH HTTP/3 规避潜在兼容问题
    "respect-rules": true,                       // DNS 请求遵循分流规则（需搭配 proxy-server-nameserver）
    "direct-nameserver-follow-policy": false,    // 直连出站强制使用 direct-nameserver，避免策略组选 DIRECT 时直拨海外 DoH 超时
    "use-hosts": true,
    "use-system-hosts": true,
    "fake-ip-filter": [...shared, ...fakeIpOnly],
    "default-nameserver": dnsCfg.defaultNameserver,
    nameserver: foreignDohViaGroup(defaultForeignGroup),
    "direct-nameserver": cnEncryptedDirect,
    ...(hasPrevProxyDns ? {} : { "proxy-server-nameserver": cnEncryptedDirect }),
    "nameserver-policy": nameserverPolicy
  };

  delete config.dns.fallback;
  delete config.dns["fallback-filter"];
}

// --- 纯工具函数 -----------------------------------------------------------

function escapeRegex(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function safeDecode(str) {
  try {
    return decodeURIComponent(str);
  } catch {
    return str;
  }
}

function ensureUnique(base, usedSet, sep = "-") {
  let candidate = base;
  let suffix = 2;
  while (usedSet.has(candidate)) {
    candidate = `${base}${sep}${suffix}`;
    suffix += 1;
  }
  usedSet.add(candidate);
  return candidate;
}

function sanitizeProfileMarker(profileName) {
  return String(profileName ?? "")
    .replace(/[\r\n|]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

// 32 位 FNV-1a 摘要：仅在多个静态 IP 共用网关 (host:port) 时区分 username，不暴露明文凭证
function fnv1aHex(str) {
  let h = 0x811c9dc5;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = (h + (h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24)) >>> 0;
  }
  return ("00000000" + h.toString(16)).slice(-8);
}

function formatHostPort(node) {
  const server = String(node.server ?? "").trim();
  const port = Number(node.port);
  const host = server.includes(":") && !server.startsWith("[") ? `[${server}]` : server;
  return `${host}:${port}`;
}

// 解析 endpoint 单行连接串：支持 ip:port、ip:port:user:pass、[IPv6]:port:user:pass 及 socks5/http(s):// URI
function parseEndpoint(raw) {
  const str = String(raw ?? "").trim();
  if (!str) return null;

  const uriMatch = str.match(
    /^(socks5|http|https):\/\/(?:([^:@\s]+)(?::([^@\s]*))?@)?(\[[^\]]+\]|[^:\s/]+):(\d{1,5})\/?$/i
  );
  if (uriMatch) {
    const scheme = uriMatch[1].toLowerCase();
    return {
      type: scheme === "https" ? "http" : scheme,
      ...(scheme === "https" ? { tls: true } : {}),
      server: uriMatch[4].replace(/^\[|\]$/g, ""),
      port: Number(uriMatch[5]),
      ...(uriMatch[2] !== undefined ? { username: safeDecode(uriMatch[2]) } : {}),
      ...(uriMatch[3] !== undefined ? { password: safeDecode(uriMatch[3]) } : {})
    };
  }

  let server = "";
  let rest = "";
  if (str.startsWith("[")) {
    const endBracket = str.indexOf("]");
    if (endBracket === -1 || str[endBracket + 1] !== ":") return null;
    server = str.slice(1, endBracket).trim();
    rest = str.slice(endBracket + 2);
  } else {
    const firstColon = str.indexOf(":");
    if (firstColon === -1) return null;
    server = str.slice(0, firstColon).trim();
    rest = str.slice(firstColon + 1);
  }

  const parts = rest.split(":");
  const portStr = (parts[0] || "").trim();
  if (!/^\d{1,5}$/.test(portStr)) return null;

  const parsed = { server, port: Number(portStr) };
  if (parts.length >= 2 && parts[1] !== "") parsed.username = parts[1];
  if (parts.length >= 3) parsed.password = parts.slice(2).join(":"); // 密码含冒号时不截断
  return parsed;
}

// 剥离 endpoint 临时字段；非空时隔离同条目残留的 server/port/username/password 防止串值
function normalizeStaticNode(node) {
  if (!node || typeof node !== "object" || Array.isArray(node)) return node;
  const { endpoint, ...rest } = node;
  if (endpoint === undefined || endpoint === null || String(endpoint).trim() === "") {
    return rest;
  }

  const { server: _s, port: _p, username: _u, password: _pw, ...others } = rest;
  const parsed = parseEndpoint(endpoint);
  if (!parsed) return others; // 格式非法时跳过该条目，不静默回退旧参数

  return {
    ...others,
    type: parsed.type || String(others.type ?? "").trim() || "socks5",
    ...(parsed.tls !== undefined ? { tls: parsed.tls } : {}),
    server: parsed.server,
    port: parsed.port,
    ...(parsed.username !== undefined ? { username: parsed.username } : {}),
    ...(parsed.password !== undefined ? { password: parsed.password } : {})
  };
}

function isValidStaticNode(node) {
  if (!node || typeof node !== "object" || Array.isArray(node)) return false;
  const type = String(node.type ?? "").trim();
  const server = String(node.server ?? "").trim();
  const port = Number(node.port);
  return (
    type !== "" &&
    !INTERNAL.serverPlaceholders.includes(server) &&
    !server.startsWith("YOUR_") &&
    Number.isInteger(port) &&
    port >= 1 &&
    port <= 65535
  );
}

// 将出站习惯写法 socks5/socks4 映射为 Mihomo listeners 合法协议名 socks
function normalizeListenerType(rawType) {
  const t = String(rawType ?? "").trim().toLowerCase();
  if (t === "socks5" || t === "socks4" || t === "socks") return "socks";
  if (t === "http") return "http";
  return "mixed";
}

// --- 单机场去前缀回退匹配工具 ---------------------------------------------
const FLAG_REGEX = /(?:\uD83C[\uDDE6-\uDDFF]){2}/;
const FLAG_GLOBAL_REGEX = /(?:\uD83C[\uDDE6-\uDDFF]){2}/g;
const LEADING_FLAGS_REGEX = /^(?:(?:\uD83C[\uDDE6-\uDDFF]){2}|\s)+/;

function buildCoreKey(flagSource, bodySource) {
  const flag = (flagSource.match(FLAG_REGEX) || [""])[0];
  const body = bodySource
    .replace(FLAG_GLOBAL_REGEX, "")
    .replace(/\s*·\s*/g, "·")
    .replace(/\s+/g, " ")
    .trim();
  return `${flag}::${body}`;
}

function splitAirportHints(airportHint) {
  return String(airportHint ?? "")
    .split(/[,，|｜/]+/)
    .map(s => s.trim())
    .filter(Boolean);
}

function isAirportMatch(prefix, hints) {
  const a = prefix.trim().toLowerCase();
  if (!a) return false;
  return hints.some(hint => {
    const b = hint.toLowerCase();
    if (a === b) return true;
    return a.length >= 2 && b.length >= 2 && (b.includes(a) || a.includes(b));
  });
}

function extractPrefixAndRest(name, hints) {
  const trimmed = name.trim();
  const stripped = trimmed.replace(LEADING_FLAGS_REGEX, "").trim();

  // 依次识别：括号前缀 -> 国旗前前缀 -> 显式分隔符 -> 空格/短横线 -> 无分隔符拼接
  let m = trimmed.match(/^[\[\【「(]\s*([^\]\】」)]{1,24}?)\s*[\]\】」)][\s|｜:：/·\-_]*/);
  if (m) return { prefix: m[1].trim(), rest: trimmed.slice(m[0].length) };

  m = stripped.match(/^[\[\【「(]\s*([^\]\】」)]{1,24}?)\s*[\]\】」)][\s|｜:：/·\-_]*/);
  if (m) return { prefix: m[1].trim(), rest: stripped.slice(m[0].length) };

  const fm = trimmed.match(FLAG_REGEX);
  if (fm && fm.index > 0) {
    const before = trimmed.slice(0, fm.index).replace(/^[\[\【「(\s]+|[\]\】」)\s|｜\-_:：/·]+$/g, "").trim();
    if (before) return { prefix: before, rest: trimmed.slice(fm.index) };
  }

  m = stripped.match(/^([^|｜:：/]{1,20}?)\s*[|｜:：/]\s*/);
  if (m) return { prefix: m[1].trim(), rest: stripped.slice(m[0].length) };

  m = stripped.match(/^([^\s\-_]{1,20})(?:\s+|\s*[-_]\s*)/);
  if (m) return { prefix: m[1].trim(), rest: stripped.slice(m[0].length) };

  for (const hint of hints) {
    if (stripped.toLowerCase().startsWith(hint.toLowerCase())) {
      return { prefix: hint, rest: stripped.slice(hint.length).replace(/^[\s|｜:：/·\-_]+/, "") };
    }
  }
  return null;
}

function matchPinnedNodes(rawNodes, validSet, liveKeyMap, airportHint) {
  const pinnedNames = Array.isArray(rawNodes)
    ? [...new Set(rawNodes.map(v => String(v ?? "").trim()).filter(Boolean))]
    : [];
  if (pinnedNames.length === 0) return [];

  const hints = splitAirportHints(airportHint);
  const matched = [];
  const seen = new Set();

  // 逐项按原序合并：单条优先精确命中，未命中且存在机场提示时尝试去前缀回退，避免混配列表命中 1 条即丢弃其余节点
  pinnedNames.forEach(pinned => {
    if (validSet.has(pinned)) {
      if (!seen.has(pinned)) {
        seen.add(pinned);
        matched.push(pinned);
      }
      return;
    }
    if (hints.length === 0) return;

    const parsed = extractPrefixAndRest(pinned, hints);
    if (!parsed || !isAirportMatch(parsed.prefix, hints)) return;
    const fallbackNode = liveKeyMap.get(buildCoreKey(pinned, parsed.rest));
    if (fallbackNode && !seen.has(fallbackNode)) {
      seen.add(fallbackNode);
      matched.push(fallbackNode);
    }
  });

  return matched;
}