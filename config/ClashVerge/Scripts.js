// =========================================================================
// Mihomo / Clash Verge 全局预处理脚本 v3.5.0 (2026-12-05)
// =========================================================================
// 结构导航：
//   [1] STATIC_CONFIG   远程私密注入点、个人静态代理与端口默认配置
//   [2] USER_CONFIG     地区分组、分流规则、节点识别与低频调优参数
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
      region: "US",            // 前置地区/国家兜底：nodes 无命中时，国家缩写仅展开对应国旗节点，地区组缩写/数字展开整组节点，底部均挂所属地区组兜底
      nodes: []                // 达标前置节点池（直接粘贴测速脚本输出的完整列表）
    },
    {
      name: "日本",
      type: "socks5",
      endpoint: "",
      udp: true,
      region: "JP",
      nodes: []
    }
  ],
  // 供指纹浏览器不同窗口直绑指定策略组，绕过分流规则且无需 TUN；目标不存在或端口冲突时自动跳过
  windowListenersEnable: false, // 独立入站端口总开关（false 或留空停用全部端口）
  windowListeners: [
    // port/proxy 留空、或添加 enable: false 时单条停用，自动跳过；为防止同一份配置被同一设备上不同 app 使用时造成端口冲突，建议端口配置写在 Merge.yaml
    // 必需字段：port (1-65535，避开 Clash Verge 默认混合端口且勿重复)；proxy (策略组名、节点名或 DIRECT，需与面板名称完全一致)；udp (false 可等效阻断浏览器 QUIC 回退 TCP)
    // 可选字段：enable (默认 true)、name (留空自动生成)、type (mixed/socks/http，默认 mixed)、listen (默认 127.0.0.1)
    { name: "bit-static-us", port: "", proxy: "🏠 静态 · 美国", udp: false },
    { name: "bit-static-jp", port: "", proxy: "🏠 静态 · 日本", udp: false },
    { name: "bit-region-us", port: "", proxy: "🇺🇸 美国",       udp: false },
    { name: "bit-region-ea", port: "", proxy: "🌏 日韩新",     udp: false },
    { name: "bit-custom",    port: "", proxy: "🚩 CustomIP",   udp: false },
    { name: "bit-overseas",  port: "", proxy: "✈️ Overseas",   udp: false }
  ]
};


// =========================================================================
// [2] 业务规则与策略配置 (USER_CONFIG)
// =========================================================================
const USER_CONFIG = {
  // 2.1 地区策略组（按国旗聚合，自动生成隐藏 url-test 组；aliases 供 region 字段匹配整个地区组）
  regionGroups: [
    { id: 1, name: "🇺🇸 美国",   auto: "⚡ 美国自动",   flags: ["🇺🇸"], aliases: ["US", "USA", "AMERICA"] },
    { id: 2, name: "🌏 日韩新", auto: "⚡ 日韩新自动", flags: ["🇯🇵", "🇰🇷", "🇸🇬"], aliases: ["JPKRSG", "EA", "EASTASIA", "APAC"] },
    { id: 3, name: "🇨🇳 港澳台", auto: "⚡ 港澳台自动", flags: ["🇭🇰", "🇹🇼", "🇲🇴"], aliases: ["HKTW", "HKTWMO", "GAT", "GREATERCHINA"] },
    { id: 4, name: "🇪🇺 欧洲",   auto: "⚡ 欧洲自动",   flags: ["🇩🇪", "🇬🇧", "🇫🇷", "🇮🇹", "🇳🇱"], aliases: ["EU", "EUR", "EUROPE"] },
    { id: 5, name: "🛒 低价区", auto: "⚡ 低价区自动", flags: ["🇹🇷", "🇦🇷", "🇳🇬", "🇮🇳", "🇧🇷", "🇵🇭", "🇪🇬", "🇺🇦", "🇵🇰", "🇮🇩", "🇲🇾", "🇹🇭", "🇻🇳"], aliases: ["LOW", "CHEAP", "LOWPRICE"] }
  ],
  otherRegionGroup: { id: 6, name: "🗺️ 其他地区", auto: "⚡ 其他地区自动", aliases: ["OTHER", "OTHERS", "MISC"] },

  // 2.2 分流规则集（按匹配阶段排列，自动驱动 rule-providers 与分域加密 DNS）
  // 规则集调序直接剪切粘贴即可：跨阶段移动仅改变匹配优先级，不影响规则拉取与 DNS 绑定
  // noResolve: 仅纯 IP 规则集设为 true，匹配时跳过域名解析且不生成 DNS 策略
  rulesets: {
    // 阶段 A：局域网豁免
    lan: [
      { id: "LocalAreaNetwork", group: "DIRECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/LocalAreaNetwork.list" }
    ],

    // 阶段 B：个人高优先级策略与广告/劫持拦截
    policy: [
      { id: "CustomIP",         group: "🚩 CustomIP", url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/CustomIP.list" },
      { id: "Direct",           group: "DIRECT",      url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Direct.list" },
      { id: "Proxy",            group: "✈️ Overseas", url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Proxy.list" },
      { id: "HKTW",             group: "🇨🇳 港澳台",    url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/HKTW.list" },
      { id: "UnBan",            group: "DIRECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/UnBan.list" },
      { id: "Reject",           group: "REJECT",      url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Reject.list" },
      { id: "Hijacking",        group: "REJECT",      url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Hijacking/Hijacking.list" },
      { id: "BanAD",            group: "REJECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/BanAD.list" },
      { id: "BanProgramAD",     group: "REJECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/BanProgramAD.list" }
    ],

    // 阶段 C：需可切换 IP 属地的国内站点（必须置于国内直连之前，防被 ChinaDomain.cn 截胡）
    cnOverride: [
      { id: "XiaoHongShu",      group: "🌎️ IPmodify", url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/XiaoHongShu/XiaoHongShu.list" }
    ],

    // 阶段 D：国内直连与 Apple（置于海外 QUIC 阻断之前，保障国内 HTTP/3 与 Apple 推送正常）
    cnDirect: [
      { id: "HoYoverse",        group: "DIRECT",      url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/HoYoverse/HoYoverse.list" },
      { id: "ChinaMedia",       group: "DIRECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaMedia.list" },
      { id: "ChinaDomain",      group: "DIRECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaDomain.list" },
      { id: "Apple",            group: "🔘 Option",   url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Apple/Apple.list" }
    ],

    // 阶段 E：海外业务、通用流媒体、下载与国内 IP 兜底
    overseas: [
      { id: "AI",               group: "🚩 CustomIP", url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/RuleSets/AI.list" },
      { id: "YouTube",          group: "▶️ YouTube",  url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/YouTube/YouTube.list" },
      { id: "GoogleCNProxyIP",  group: "🚩 CustomIP", url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Ruleset/GoogleCNProxyIP.list" },
      { id: "Google",           group: "🚩 CustomIP", url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Ruleset/Google.list" },
      { id: "Bybit",            group: "🇨🇳 港澳台",    url: "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/RuleSets/Bybit.list" },
      { id: "Microsoft",        group: "🔘 Option",   url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Microsoft/Microsoft.list" },
      { id: "Game",             group: "🎮 Game",     url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Game/Game.list" },
      { id: "Telegram",         group: "✈️ Overseas", url: "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Telegram/Telegram.list" },
      { id: "ProxyMedia",       group: "✈️ Overseas", url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ProxyMedia.list" },
      { id: "ProxyGFWlist",     group: "✈️ Overseas", url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ProxyGFWlist.list" },
      { id: "Download",         group: "📥 Download", url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Download.list" },
      { id: "ChinaIp",          group: "DIRECT",      url: "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaIp.list", noResolve: true }
    ]
  },

  // 2.3 内联探测屏蔽规则（拦截单栈 IP 探测与前端遥测；ping0.cc 主站走 CustomIP 检测出口）
  probeBlockRules: [
    "AND,((NETWORK,UDP),(DST-PORT,443),(DOMAIN-SUFFIX,ping0.cc)),REJECT",
    "DOMAIN,ipv4.ping0.cc,REJECT",
    "DOMAIN,ipv4.icanhazip.com,REJECT",
    "DOMAIN,ipv4.ip.sb,REJECT",
    "DOMAIN,browser-intake-datadoghq.com,REJECT",
    "DOMAIN,openai.qualtrics.com,REJECT",
    "DOMAIN-SUFFIX,ping0.cc,🚩 CustomIP"
  ],

  // 2.4 通用非代理信息过滤（排除套餐、流量、公告、官网等订阅信息项）
  excludePattern: /剩余|套餐|到期|流量|更新|网址|重置|官网|防失联|过期|群组|频道|订阅|客服|公告|维护|邀请/i,

  // 2.5 国家/地区识别表（同时用于节点打国旗与 region 国家缩写按国过滤展开/反查所属地区组）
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

  // 2.6 低频调优参数（DNS 上游、测速参数与 Sniffer / Fake-IP 跳过域名）
  tuning: {
    urlTest: {
      url: "https://www.gstatic.com/generate_204",
      interval: 300,
      timeout: 5000,
      tolerance: 50,
      expectedStatus: "204"
    },
    dns: {
      defaultNameserver: ["tls://223.5.5.5", "tls://1.12.12.12"],
      cnEncrypted: [
        "https://dns.alidns.com/dns-query",
        "https://doh.pub/dns-query"
      ],
      foreignDoh: [
        "https://1.1.1.1/dns-query",
        "https://1.0.0.1/dns-query",
        "https://8.8.8.8/dns-query"
      ],
      // 日常直连策略组复用国内加密 DNS，避免直连海外 DoH 超时拖慢解析
      directGroups: ["DIRECT", "🔘 Option", "🌎️ IPmodify", "📥 Download"],
      // 额外按策略组指定海外 DoH 出口的域名
      extraForeignPolicy: {
        "+.ping0.cc": "🚩 CustomIP"
      }
    },
    bypassDomains: {
      // Sniffer 与 Fake-IP 共享的局域网、系统连通性探测与 NTP 域名
      shared: [
        "*.lan", "*.local", "*.arpa", "localhost", "localhost.localdomain",
        "router.asus.com", "routerlogin.net", "captive.apple.com",
        "+.push.apple.com", "+.icloud.com", "+.apple.com",
        "msftconnecttest.com", "www.msftconnecttest.com", "+.msftncsi.com",
        "connectivitycheck.gstatic.com", "connectivitycheck.android.com",
        "clients3.google.com", "clients4.google.com", "android.clients.google.com",
        "time.*", "ntp.*", "+.market.xiaomi.com", "localhost.ptlogin2.qq.com",
        "+._dns-sd._udp.*", "+._services._dns-sd._udp.*"
      ],
      // 仅 Sniffer 跳过（如 Cloudflare ECH 公共外层 SNI）
      snifferOnly: [
        "cloudflare-ech.com"
      ],
      // 仅 Fake-IP 返回真实 IP（国产手机探测、运营商一键认证、网银支付）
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
        "+.pingan.com.cn", "+.alipay.com", "+.alipayobjects.com", "id6.me"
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
  // 与外部测速脚本约定的命名协议，请勿随意改动
  names: {
    staticGroupPrefix: "🏠 静态 · ",
    probeGroup: "🧪 测速前置",
    probeProxyPrefix: "🧪 静态测速探针|",
    profileMarkerPrefix: "🧪 订阅标识|"
  },
  serverPlaceholders: ["", "1.2.3.4", "example.com", "服务器IP或域名"]
};

function main(config, profileName = "") {
  if (!config || !Array.isArray(config.proxies) || config.proxies.length === 0) {
    return config;
  }

  // 1. 基础连接参数与域名嗅探
  applyBaseSettings(config);

  // 2. 提取 Merge / 远程注入覆写参数并规范化静态代理清单
  const overrides = extractMergeOverrides(config, profileName);
  const staticEntries = prepareStaticEntries(overrides.rawStaticList);

  // 3. 节点国旗标注、地区归类与 region 国家/地区缩写映射
  const regions = tagAndGroupRegions(config.proxies);

  // 4. 生成多静态 IP 链式代理节点与隐藏测速探针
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

  // 7. 构建规则集、分流规则与分域加密 DNS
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
      // 探针名编码「显示名|存储键」，供外部测速脚本获取可读名与稳定主键
      probeProxyName: `${INTERNAL.names.probeProxyPrefix}${displayName}|${storageKey}`
    };
  });
}

// --- 阶段 3：节点打国旗、地区分组与 region 国家/地区缩写映射 -----------------
function tagAndGroupRegions(proxies) {
  const compiledCountries = USER_CONFIG.countries.map(item => ({
    flag: item.flag,
    keywordRegex: item.keywords.length > 0
      ? new RegExp(item.keywords.map(escapeRegex).join("|"), "i")
      : null,
    codes: item.codes || []
  }));

  proxies.forEach(proxy => {
    if (!proxy || typeof proxy.name !== "string") return;
    const name = proxy.name;
    // 已有明确国旗的节点跳过关键词补标，防止「🇺🇸 深港IPLC-洛杉矶」因入口关键词被贴双国旗跨区误归类
    if (FLAG_REGEX.test(name)) return;
    for (const entry of compiledCountries) {
      const matchedKeyword = entry.keywordRegex && entry.keywordRegex.test(name);
      const matchedCode = !matchedKeyword && entry.codes.some(code => hasCountryCode(name, code));
      if (matchedKeyword || matchedCode) {
        proxy.name = `${entry.flag} ${name}`;
        break;
      }
    }
  });

  const baseProxyNames = [...new Set(proxies.map(p => p && p.name).filter(Boolean))];
  const validNormalNames = baseProxyNames.filter(n => !USER_CONFIG.excludePattern.test(n));

  const allDefinedFlags = new Set(USER_CONFIG.regionGroups.flatMap(g => g.flags));
  const resolvedRegionGroups = USER_CONFIG.regionGroups.map(group => ({
    id: group.id,
    name: group.name,
    auto: group.auto,
    flags: group.flags,
    aliases: group.aliases || [],
    nodes: validNormalNames.filter(n => group.flags.some(flag => n.includes(flag)))
  }));

  resolvedRegionGroups.push({
    id: USER_CONFIG.otherRegionGroup.id,
    name: USER_CONFIG.otherRegionGroup.name,
    auto: USER_CONFIG.otherRegionGroup.auto,
    flags: [],
    aliases: USER_CONFIG.otherRegionGroup.aliases || [],
    nodes: validNormalNames.filter(n => ![...allDefinedFlags].some(flag => n.includes(flag)))
  });

  // 仅保留非空地区组，避免面板出现空组
  const activeRegionGroups = resolvedRegionGroups.filter(g => g.nodes.length > 0);
  const activeRegionById = new Map(activeRegionGroups.map(g => [g.id, g]));

  // 1) 地区策略组映射：缩写 (JPKRSG/EU/HKTW) 或旧版数字编号 (1-6) -> 展开整个地区策略组节点
  const regionGroupTokenToId = new Map();
  const flagToRegionId = new Map();
  resolvedRegionGroups.forEach(g => {
    regionGroupTokenToId.set(String(g.id), g.id);
    g.aliases.forEach(alias => regionGroupTokenToId.set(String(alias).toUpperCase(), g.id));
    g.flags.forEach(flag => flagToRegionId.set(flag, g.id));
  });

  // 2) 国家 ISO 缩写映射：(JP/HK/SG/CA 等) -> 仅展开该国国旗节点，兜底策略组指向其所属地区组
  const countryCodeToEntry = new Map();
  USER_CONFIG.countries.forEach(c => {
    const regionId = flagToRegionId.get(c.flag) || USER_CONFIG.otherRegionGroup.id;
    const countryNodes = validNormalNames.filter(n => n.includes(c.flag));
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
      list.forEach(n => {
        if (!seenNodes.has(n)) {
          seenNodes.add(n);
          nodes.push(n);
        }
      });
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

// --- 阶段 4：构建多静态 IP 链式代理节点 (dialer-proxy) 与隐藏探针 -----------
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
  let hasProbeProxy = false;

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

      // 1) 专属隐藏测速探针（共用 🧪 测速前置 组）
      if (pushUniqueProxy({
        ...staticTemplate,
        name: entry.probeProxyName,
        "dialer-proxy": INTERNAL.names.probeGroup
      })) {
        hasProbeProxy = true;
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

  return { staticProxyGroups, hasProbeProxy };
}

// --- 阶段 5：构建策略组 (proxy-groups) ------------------------------------
function buildProxyGroups(config, regions, staticChains, cleanProfileName) {
  const { validNormalNames, activeRegionGroups, allRegionGroupNames } = regions;
  const { staticProxyGroups, hasProbeProxy } = staticChains;
  const staticGroupNames = staticProxyGroups.map(g => g.name);
  const ut = USER_CONFIG.tuning.urlTest;

  // 地区与全局自动测速组仅测机场节点（不触及静态 IP），lazy: false 保持热态
  const createUrlTestGroup = (name, nodeList, hidden = false) => ({
    name,
    type: "url-test",
    url: ut.url,
    interval: ut.interval,
    timeout: ut.timeout,
    tolerance: ut.tolerance,
    lazy: false,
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

    // 全局与后台隐藏地区自动测速组
    createUrlTestGroup("📶 Auto", validNormalNames, false),
    ...activeRegionGroups.map(g => createUrlTestGroup(g.auto, g.nodes, true)),

    // 隐藏测速前置选择器（仅外部测速脚本通过 REST API 调度）
    ...(hasProbeProxy && validNormalNames.length > 0 ? [{
      name: INTERNAL.names.probeGroup,
      type: "select",
      hidden: true,
      proxies: validNormalNames
    }] : []),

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
      port,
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

// --- 阶段 7：构建规则集 (rule-providers)、分流规则与分域加密 DNS -----------
function buildRulesAndDns(config) {
  const { rulesets, probeBlockRules } = USER_CONFIG;
  const allRulesets = Object.values(rulesets).flat();
  const ruleProviders = {};

  allRulesets.forEach(item => {
    const providerName = `script_${item.id}`;
    ruleProviders[providerName] = {
      type: "http",
      behavior: "classical",
      format: "text",
      path: `./rules/${providerName}.list`,
      url: item.url,
      interval: 86400,
      "size-limit": 33554432,
      proxy: "📶 Auto"
    };
  });
  config["rule-providers"] = ruleProviders;

  // 校验目标策略组是否存在，防止当前订阅缺少某地区节点（如港澳台）时引发内核校验失败
  const validTargets = new Set([
    "DIRECT",
    "REJECT",
    ...(Array.isArray(config["proxy-groups"]) ? config["proxy-groups"].map(g => g.name) : [])
  ]);
  const defaultFallback = validTargets.has("✈️ Overseas") ? "✈️ Overseas" : "DIRECT";

  const resolveRuleGroup = item => {
    if (validTargets.has(item.group)) return item.group;
    if (item.fallback && validTargets.has(item.fallback)) return item.fallback;
    return defaultFallback;
  };

  const toRuleLines = list => list.map(item => {
    const targetGroup = resolveRuleGroup(item);
    return item.noResolve
      ? `RULE-SET,script_${item.id},${targetGroup},no-resolve`
      : `RULE-SET,script_${item.id},${targetGroup}`;
  });

  // 规则顺序：局域网/NTP -> 探测屏蔽 -> 策略与广告 -> 可切属地国内站 -> 国内与 Apple -> 海外 QUIC 阻断 -> 海外业务 -> 国内 IP/兜底
  config.rules = [
    "GEOIP,LAN,DIRECT,no-resolve",
    "AND,((NETWORK,UDP),(DST-PORT,123)),DIRECT",
    ...toRuleLines(rulesets.lan),
    ...probeBlockRules,
    ...toRuleLines(rulesets.policy),
    ...toRuleLines(rulesets.cnOverride),
    ...toRuleLines(rulesets.cnDirect),
    "DOMAIN-SUFFIX,cn,DIRECT",
    // 阻断非国内 IP 的 UDP 443 (QUIC) 促使其回退 TCP；普通 TCP 在 NETWORK,UDP 处直接短路
    "AND,((NETWORK,UDP),(DST-PORT,443),(NOT,((GEOIP,CN)))),REJECT",
    ...toRuleLines(rulesets.overseas),
    "GEOIP,CN,DIRECT",
    "MATCH,♾️ Final"
  ];

  // 分域加密 DNS：通过 #策略组名 让海外 DoH 解析出口随策略组切换同步跟随
  const dnsCfg = USER_CONFIG.tuning.dns;
  const directDnsGroups = new Set(dnsCfg.directGroups);
  const foreignDohViaGroup = groupName => dnsCfg.foreignDoh.map(url => `${url}#${groupName}`);

  const nameserverPolicy = {};
  Object.entries(dnsCfg.extraForeignPolicy).forEach(([domain, group]) => {
    const targetGroup = validTargets.has(group) ? group : defaultFallback;
    nameserverPolicy[domain] = foreignDohViaGroup(targetGroup);
  });
  allRulesets.forEach(item => {
    const targetGroup = resolveRuleGroup(item);
    if (targetGroup === "REJECT" || item.noResolve) return;
    nameserverPolicy[`rule-set:script_${item.id}`] = directDnsGroups.has(targetGroup)
      ? dnsCfg.cnEncrypted
      : foreignDohViaGroup(targetGroup);
  });

  const { shared, fakeIpOnly } = USER_CONFIG.tuning.bypassDomains;
  config.dns = {
    enable: true,
    "cache-algorithm": "arc",
    "enhanced-mode": "fake-ip",
    "fake-ip-range": "198.18.0.1/16",
    "fake-ip-filter-mode": "blacklist",
    "prefer-h3": false,                         // 配合 respect-rules 关闭 DoH HTTP/3 规避潜在兼容问题
    "respect-rules": true,                      // DNS 请求遵循分流规则（需搭配 proxy-server-nameserver）
    "use-hosts": true,
    "use-system-hosts": true,
    "fake-ip-filter": [...shared, ...fakeIpOnly],
    "default-nameserver": dnsCfg.defaultNameserver,
    nameserver: dnsCfg.cnEncrypted,
    "direct-nameserver": dnsCfg.cnEncrypted,
    "proxy-server-nameserver": dnsCfg.cnEncrypted, // 代理域名走国内加密 DNS，防止解析循环依赖
    "nameserver-policy": nameserverPolicy
  };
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

// 国家代码词边界校验：允许 US01 等后接数字，但排除 "100GB" 等前接数字的流量单位误匹配
function hasCountryCode(name, code) {
  const escaped = escapeRegex(code);
  if (new RegExp(`\\d+\\s*${escaped}(?=$|[^A-Za-z])`, "i").test(name)) return false;
  return new RegExp(`(?:^|[^A-Za-z0-9])${escaped}(?=$|[^A-Za-z])`, "i").test(name);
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