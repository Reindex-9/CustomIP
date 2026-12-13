#!/usr/bin/env python3
"""
Mihomo MRS 离线规则编译与等价性回归验证工具

职责：
  1. 按 Scripts.js 原始五阶段优先级加载全部 27 份规则源（仓库自建规则优先读本地，外部源支持重试与缓存兜底）
  2. 将每份规则精确拆分为：
       - domain/*.mrs    （18 个阶段有序域名基数树 + 1 个海外 QUIC 零 DNS 拦截树）
       - ip/*.mrs        （10 个跨阶段精确差集、两两互斥的 IP-CIDR 前缀树 + 1 个 ChinaIp 前缀树）
       - classical/*.list（18 个极简零 DNS 残余规则集，仅保留 DOMAIN-KEYWORD / PROCESS-NAME / IP-ASN,no-resolve 等）
  3. 调用 `mihomo convert-ruleset` 编译全部 `.mrs` 二进制文件
  4. 运行全量路由等价回归校验（原 27 规则集顺序 Oracle vs 编译后流水线），Diff != 0 直接中止构建
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

# 空桶占位哨兵（RFC 6761 保留不可解析域名 / RFC 5737 保留不可路由网段），防止 mihomo 加载空规则集报错
SENTINEL_DOMAIN = "empty.invalid"
SENTINEL_IPCIDR = "192.0.2.254/32"
SENTINEL_CLASSICAL = f"DOMAIN,{SENTINEL_DOMAIN}"

# 静态目标组键名与 Mihomo 策略组名映射
GROUP_KEYS: Dict[str, str] = {
    "DIRECT": "direct",
    "REJECT": "reject",
    "🚩 CustomIP": "customip",
    "✈️ Overseas": "overseas",
    "🇨🇳 港澳台": "hktw",
    "🌎️ IPmodify": "ipmodify",
    "🔘 Option": "option",
    "▶️ YouTube": "youtube",
    "🎮 Game": "game",
    "📥 Download": "download",
}

# 10 个常规 IP-CIDR 互斥桶顺序（不含 ChinaIp，ChinaIp 独立输出为 ip/cn.mrs）
IP_GROUP_ORDER: List[str] = [
    "direct",
    "reject",
    "customip",
    "overseas",
    "hktw",
    "ipmodify",
    "option",
    "youtube",
    "game",
    "download",
]

# 27 份规则源（严格保持 Scripts.js v3.5.0 原始五阶段与组内先后顺序）
# local_path: 仓库内相对路径（存在时直接读取本地，消除 GitHub Raw CDN 缓存延迟）
# bucket: 归属的连续同目标合并桶 ID（Stage A-E 共 18 个域名/残余桶 + 1 个纯 IP ChinaIp）
SOURCES: List[Dict[str, object]] = [
    # 阶段 A：局域网豁免
    {
        "stage": "lan",
        "id": "LocalAreaNetwork",
        "bucket": "lan_direct",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/LocalAreaNetwork.list",
    },
    # 阶段 B：个人高优先级策略与广告/劫持拦截
    {
        "stage": "policy",
        "id": "CustomIP",
        "bucket": "policy_customip",
        "group": "🚩 CustomIP",
        "local_path": "Rules/Policies/CustomIP.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/CustomIP.list",
    },
    {
        "stage": "policy",
        "id": "Direct",
        "bucket": "policy_direct",
        "group": "DIRECT",
        "local_path": "Rules/Policies/Direct.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Direct.list",
    },
    {
        "stage": "policy",
        "id": "Proxy",
        "bucket": "policy_proxy",
        "group": "✈️ Overseas",
        "local_path": "Rules/Policies/Proxy.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Proxy.list",
    },
    {
        "stage": "policy",
        "id": "HKTW",
        "bucket": "policy_hktw",
        "group": "🇨🇳 港澳台",
        "local_path": "Rules/Policies/HKTW.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/HKTW.list",
    },
    {
        "stage": "policy",
        "id": "UnBan",
        "bucket": "policy_unban",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/UnBan.list",
    },
    {
        "stage": "policy",
        "id": "Reject",
        "bucket": "policy_reject",
        "group": "REJECT",
        "local_path": "Rules/Policies/Reject.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/Policies/Reject.list",
    },
    {
        "stage": "policy",
        "id": "Hijacking",
        "bucket": "policy_reject",
        "group": "REJECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Hijacking/Hijacking.list",
    },
    {
        "stage": "policy",
        "id": "BanAD",
        "bucket": "policy_reject",
        "group": "REJECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/BanAD.list",
    },
    {
        "stage": "policy",
        "id": "BanProgramAD",
        "bucket": "policy_reject",
        "group": "REJECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/BanProgramAD.list",
    },
    # 阶段 C：需可切换 IP 属地的国内站点
    {
        "stage": "cnOverride",
        "id": "XiaoHongShu",
        "bucket": "cn_ipmodify",
        "group": "🌎️ IPmodify",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/XiaoHongShu/XiaoHongShu.list",
    },
    # 阶段 D：国内直连与 Apple
    {
        "stage": "cnDirect",
        "id": "HoYoverse",
        "bucket": "cn_direct",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/HoYoverse/HoYoverse.list",
    },
    {
        "stage": "cnDirect",
        "id": "ChinaMedia",
        "bucket": "cn_direct",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaMedia.list",
    },
    {
        "stage": "cnDirect",
        "id": "ChinaDomain",
        "bucket": "cn_direct",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaDomain.list",
    },
    {
        "stage": "cnDirect",
        "id": "Apple",
        "bucket": "cn_apple",
        "group": "🔘 Option",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Apple/Apple.list",
    },
    # 阶段 E：海外业务、通用流媒体、下载与国内 IP 兜底
    {
        "stage": "overseas",
        "id": "AI",
        "bucket": "overseas_ai",
        "group": "🚩 CustomIP",
        "local_path": "Rules/RuleSets/AI.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/RuleSets/AI.list",
    },
    {
        "stage": "overseas",
        "id": "YouTube",
        "bucket": "overseas_youtube",
        "group": "▶️ YouTube",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/YouTube/YouTube.list",
    },
    {
        "stage": "overseas",
        "id": "GoogleCNProxyIP",
        "bucket": "overseas_google",
        "group": "🚩 CustomIP",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Ruleset/GoogleCNProxyIP.list",
    },
    {
        "stage": "overseas",
        "id": "Google",
        "bucket": "overseas_google",
        "group": "🚩 CustomIP",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Ruleset/Google.list",
    },
    {
        "stage": "overseas",
        "id": "Bybit",
        "bucket": "overseas_bybit",
        "group": "🇨🇳 港澳台",
        "local_path": "Rules/RuleSets/Bybit.list",
        "url": "https://raw.githubusercontent.com/Reindex-9/CustomIP/refs/heads/main/Rules/RuleSets/Bybit.list",
    },
    {
        "stage": "overseas",
        "id": "Microsoft",
        "bucket": "overseas_microsoft",
        "group": "🔘 Option",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Microsoft/Microsoft.list",
    },
    {
        "stage": "overseas",
        "id": "Game",
        "bucket": "overseas_game",
        "group": "🎮 Game",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Game/Game.list",
    },
    {
        "stage": "overseas",
        "id": "Telegram",
        "bucket": "overseas_proxy",
        "group": "✈️ Overseas",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/Telegram/Telegram.list",
    },
    {
        "stage": "overseas",
        "id": "ProxyMedia",
        "bucket": "overseas_proxy",
        "group": "✈️ Overseas",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ProxyMedia.list",
    },
    {
        "stage": "overseas",
        "id": "ProxyGFWlist",
        "bucket": "overseas_proxy",
        "group": "✈️ Overseas",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ProxyGFWlist.list",
    },
    {
        "stage": "overseas",
        "id": "Download",
        "bucket": "overseas_download",
        "group": "📥 Download",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Download.list",
    },
    {
        "stage": "overseas",
        "id": "ChinaIp",
        "bucket": "cn_ip",
        "group": "DIRECT",
        "local_path": None,
        "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/ChinaIp.list",
        "ip_only": True,
    },
]

# 18 个有序域名/残余桶定义（与 Scripts.js v4.0.0 严格一一对应）
DOMAIN_BUCKETS: List[Tuple[str, str, str]] = [
    ("lan_direct", "lan", "DIRECT"),
    ("policy_customip", "policy", "🚩 CustomIP"),
    ("policy_direct", "policy", "DIRECT"),
    ("policy_proxy", "policy", "✈️ Overseas"),
    ("policy_hktw", "policy", "🇨🇳 港澳台"),
    ("policy_unban", "policy", "DIRECT"),
    ("policy_reject", "policy", "REJECT"),
    ("cn_ipmodify", "cnOverride", "🌎️ IPmodify"),
    ("cn_direct", "cnDirect", "DIRECT"),
    ("cn_apple", "cnDirect", "🔘 Option"),
    ("overseas_ai", "overseas", "🚩 CustomIP"),
    ("overseas_youtube", "overseas", "▶️ YouTube"),
    ("overseas_google", "overseas", "🚩 CustomIP"),
    ("overseas_bybit", "overseas", "🇨🇳 港澳台"),
    ("overseas_microsoft", "overseas", "🔘 Option"),
    ("overseas_game", "overseas", "🎮 Game"),
    ("overseas_proxy", "overseas", "✈️ Overseas"),
    ("overseas_download", "overseas", "📥 Download"),
]

# 纯海外代理桶（用于生成零 DNS 海外 QUIC 阻断树 domain/overseas_quic.mrs）
# 不含可能直连国内的 overseas_microsoft / overseas_game / overseas_download
OVERSEAS_QUIC_BUCKETS: Set[str] = {
    "overseas_ai",
    "overseas_youtube",
    "overseas_google",
    "overseas_bybit",
    "overseas_proxy",
}

# 与 Scripts.js 内联 probeBlockRules 对齐，用于跨阶段遮蔽修剪与等价回归验证
INLINE_PROBE_EXACT_DOMAINS: Dict[str, str] = {
    "ipv4.ping0.cc": "REJECT",
    "ipv4.icanhazip.com": "REJECT",
    "ipv4.ip.sb": "REJECT",
    "browser-intake-datadoghq.com": "REJECT",
    "openai.qualtrics.com": "REJECT",
}
INLINE_PROBE_SUFFIX_DOMAINS: Dict[str, str] = {
    "ping0.cc": "🚩 CustomIP",
}

# Mihomo 原生支持的零 DNS 残余 classical 规则类型
ZERO_DNS_CLASSICAL_TYPES: Set[str] = {
    "DOMAIN-KEYWORD",
    "DOMAIN-WILDCARD",
    "DOMAIN-REGEX",
    "PROCESS-NAME",
    "PROCESS-NAME-REGEX",
    "PROCESS-PATH",
    "PROCESS-PATH-REGEX",
    "DST-PORT",
    "SRC-PORT",
    "NETWORK",
    "IN-TYPE",
    "IN-NAME",
    "UID",
}

# IP 辅助型 classical 规则（强制追加 no-resolve，确保绝不在域名阶段触发本地 DNS 解析）
IP_NORESOLVE_CLASSICAL_TYPES: Set[str] = {
    "IP-ASN",
    "SRC-IP-CIDR",
    "GEOIP",
}

# 宽松域名合法性校验（兼容下划线服务记录与多级合法标号，剔除空白与非法控制字符）
DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$", re.IGNORECASE)

# 局域网网段（用于验证器模拟第一条规则 GEOIP,LAN,DIRECT,no-resolve）
LAN_V4_NETS = [
    ipaddress.IPv4Network("0.0.0.0/8"),
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("100.64.0.0/10"),
    ipaddress.IPv4Network("127.0.0.0/8"),
    ipaddress.IPv4Network("169.254.0.0/16"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("224.0.0.0/4"),
    ipaddress.IPv4Network("240.0.0.0/4"),
]
LAN_V6_NETS = [
    ipaddress.IPv6Network("::1/128"),
    ipaddress.IPv6Network("fc00::/7"),
    ipaddress.IPv6Network("fe80::/10"),
    ipaddress.IPv6Network("ff00::/8"),
]


class ParsedRuleset:
    """单份规则源解析结果。"""

    def __init__(self, source_id: str, bucket: str, group: str, stage: str) -> None:
        self.source_id = source_id
        self.bucket = bucket
        self.group = group
        self.stage = stage
        self.exact_domains: Set[str] = set()
        self.suffix_domains: Set[str] = set()
        self.v4_nets: List[ipaddress.IPv4Network] = []
        self.v6_nets: List[ipaddress.IPv6Network] = []
        self.classical_lines: List[str] = []
        self.raw_line_count: int = 0
        self.ignored_count: int = 0
        self.ignored_types: Dict[str, int] = {}


def is_valid_domain(domain: str) -> bool:
    if not domain or len(domain) > 253 or " " in domain or "/" in domain:
        return False
    # 排除纯 IPv4 误写入 DOMAIN/DOMAIN-SUFFIX 的脏数据
    try:
        ipaddress.ip_address(domain)
        return False
    except ValueError:
        pass
    labels = domain.split(".")
    return all(bool(DOMAIN_LABEL_RE.match(lbl)) for lbl in labels)


def clean_domain(raw: str) -> Optional[str]:
    d = raw.strip().lower()
    while d.startswith("+.") or d.startswith("*.") or d.startswith("."):
        if d.startswith("+.") or d.startswith("*."):
            d = d[2:]
        else:
            d = d[1:]
    d = d.rstrip(".")
    return d if is_valid_domain(d) else None


def normalize_classical_line(rule_type: str, parts: List[str]) -> Optional[str]:
    """规范化残余 classical 规则行，剔除目标策略位并按需强制补充 no-resolve。"""
    if len(parts) < 2:
        return None
    val = parts[1].strip()
    if not val:
        return None

    extras = [p.strip().lower() for p in parts[2:] if p.strip()]
    if rule_type in IP_NORESOLVE_CLASSICAL_TYPES:
        return f"{rule_type},{val},no-resolve"

    if rule_type == "DOMAIN-KEYWORD":
        return f"DOMAIN-KEYWORD,{val.lower()}"

    if rule_type in ZERO_DNS_CLASSICAL_TYPES:
        if "no-resolve" in extras:
            return f"{rule_type},{val},no-resolve"
        return f"{rule_type},{val}"

    return None


def parse_ruleset_text(
    text: str, source_id: str, bucket: str, group: str, stage: str
) -> ParsedRuleset:
    """解析 Clash classical 文本或 YAML payload 格式规则列表。"""
    parsed = ParsedRuleset(source_id, bucket, group, stage)
    seen_classical: Set[str] = set()

    for raw_line in text.lstrip("\ufeff").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//") or line.startswith(";"):
            continue
        if line == "payload:" or line.startswith("payload:"):
            continue
        # 兼容 YAML 列表前缀 `- 'DOMAIN-SUFFIX,example.com'`
        if line.startswith("- "):
            line = line[2:].strip()
        # 剥离行尾注释
        hash_idx = line.find(" #")
        if hash_idx != -1:
            line = line[:hash_idx].strip()
        line = line.strip("'\"")
        if not line:
            continue

        parsed.raw_line_count += 1
        parts = [p.strip() for p in line.split(",")]
        rule_type = parts[0].upper()

        if rule_type == "DOMAIN" and len(parts) >= 2:
            d = clean_domain(parts[1])
            if d:
                parsed.exact_domains.add(d)
            else:
                parsed.ignored_count += 1
                parsed.ignored_types["INVALID_DOMAIN"] = parsed.ignored_types.get("INVALID_DOMAIN", 0) + 1
            continue

        if rule_type == "DOMAIN-SUFFIX" and len(parts) >= 2:
            d = clean_domain(parts[1])
            if d:
                parsed.suffix_domains.add(d)
            else:
                parsed.ignored_count += 1
                parsed.ignored_types["INVALID_SUFFIX"] = parsed.ignored_types.get("INVALID_SUFFIX", 0) + 1
            continue

        if rule_type in ("IP-CIDR", "IP-CIDR6") and len(parts) >= 2:
            try:
                net = ipaddress.ip_network(parts[1], strict=False)
                if isinstance(net, ipaddress.IPv4Network):
                    parsed.v4_nets.append(net)
                else:
                    parsed.v6_nets.append(net)
            except ValueError:
                parsed.ignored_count += 1
                parsed.ignored_types["INVALID_IP"] = parsed.ignored_types.get("INVALID_IP", 0) + 1
            continue

        norm_cls = normalize_classical_line(rule_type, parts)
        if norm_cls:
            if norm_cls not in seen_classical:
                seen_classical.add(norm_cls)
                parsed.classical_lines.append(norm_cls)
        else:
            parsed.ignored_count += 1
            parsed.ignored_types[rule_type] = parsed.ignored_types.get(rule_type, 0) + 1

    return parsed


def fetch_url_with_retry(url: str, retries: int = 3, timeout: int = 20) -> str:
    last_err: Optional[Exception] = None
    headers = {"User-Agent": "CustomIP-MRS-Builder/1.0"}
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                return resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"下载失败 ({url}): {last_err}")


def load_one_source(
    src: Dict[str, object],
    repo_root: Path,
    cache_dir: Optional[Path],
    out_cache_dir: Path,
) -> Tuple[str, str, str]:
    """加载单份规则文本，返回 (source_id, origin_tag, text)。"""
    src_id = str(src["id"])
    local_rel = src.get("local_path")
    url = str(src["url"])

    if local_rel:
        local_file = repo_root / str(local_rel)
        if local_file.is_file():
            text = local_file.read_text(encoding="utf-8", errors="replace")
            return src_id, f"local:{local_rel}", text

    try:
        text = fetch_url_with_retry(url)
        (out_cache_dir / f"{src_id}.list").write_text(text, encoding="utf-8")
        return src_id, "remote", text
    except Exception as exc:
        if cache_dir is not None:
            cached = cache_dir / f"{src_id}.list"
            if cached.is_file():
                text = cached.read_text(encoding="utf-8", errors="replace")
                (out_cache_dir / f"{src_id}.list").write_text(text, encoding="utf-8")
                return src_id, f"cache_fallback({exc})", text
        raise RuntimeError(f"规则源 {src_id} 获取失败且无可用缓存：{exc}") from exc


def iter_parent_suffixes(domain: str, include_self: bool = False) -> Iterable[str]:
    """枚举域名的所有父后缀（可选含自身），如 a.b.c -> b.c, c。"""
    parts = domain.split(".")
    start = 0 if include_self else 1
    for i in range(start, len(parts)):
        yield ".".join(parts[i:])


def prune_intra_bucket_domains(
    exact: Set[str], suffix: Set[str]
) -> Tuple[Set[str], Set[str]]:
    """桶内去冗：若父后缀已在同桶 suffix 集合中，则剔除被覆盖的子后缀与精确域名。"""
    pruned_suffix: Set[str] = set()
    for s in sorted(suffix, key=lambda x: (x.count("."), x)):
        if any(parent in pruned_suffix for parent in iter_parent_suffixes(s, include_self=False)):
            continue
        pruned_suffix.add(s)

    pruned_exact: Set[str] = set()
    for d in exact:
        if any(parent in pruned_suffix for parent in iter_parent_suffixes(d, include_self=True)):
            continue
        pruned_exact.add(d)

    return pruned_exact, pruned_suffix


def prune_shadowed_domains(
    exact: Set[str],
    suffix: Set[str],
    covered_exact: Set[str],
    covered_suffix: Set[str],
) -> Tuple[Set[str], Set[str]]:
    """跨桶去冗：剔除已被更高优先级桶完全遮蔽的精确域名与后缀域名（严格保真，不丢失部分重叠）。"""
    kept_suffix: Set[str] = set()
    for s in suffix:
        if any(parent in covered_suffix for parent in iter_parent_suffixes(s, include_self=True)):
            continue
        kept_suffix.add(s)

    kept_exact: Set[str] = set()
    for d in exact:
        if d in covered_exact:
            continue
        if any(parent in covered_suffix for parent in iter_parent_suffixes(d, include_self=True)):
            continue
        kept_exact.add(d)

    return kept_exact, kept_suffix


def merge_intervals(intervals: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """将闭区间列表合并为排序且两两不相邻的规范区间列表。"""
    if not intervals:
        return []
    intervals.sort()
    merged: List[Tuple[int, int]] = [intervals[0]]
    for lo, hi in intervals[1:]:
        prev_lo, prev_hi = merged[-1]
        if lo <= prev_hi + 1:
            if hi > prev_hi:
                merged[-1] = (prev_lo, hi)
        else:
            merged.append((lo, hi))
    return merged


def subtract_intervals(
    incoming: List[Tuple[int, int]], claimed: List[Tuple[int, int]]
) -> List[Tuple[int, int]]:
    """双指针 O(M+K) 精确区间差集：返回 incoming \\ claimed。"""
    if not incoming or not claimed:
        return list(incoming)
    res: List[Tuple[int, int]] = []
    j = 0
    n_claimed = len(claimed)
    for lo, hi in incoming:
        cur = lo
        while j < n_claimed and claimed[j][1] < cur:
            j += 1
        k = j
        while k < n_claimed and claimed[k][0] <= hi:
            c_lo, c_hi = claimed[k]
            if c_lo > cur:
                res.append((cur, min(hi, c_lo - 1)))
            cur = max(cur, c_hi + 1)
            if cur > hi:
                break
            k += 1
        if cur <= hi:
            res.append((cur, hi))
    return res


def intervals_to_cidrs(
    intervals: List[Tuple[int, int]], version: int
) -> List[str]:
    """将合并后的整数闭区间还原为最简 CIDR 字符串列表。"""
    addr_cls = ipaddress.IPv4Address if version == 4 else ipaddress.IPv6Address
    out: List[str] = []
    for lo, hi in intervals:
        for net in ipaddress.summarize_address_range(addr_cls(lo), addr_cls(hi)):
            out.append(str(net))
    return out


def compile_mrs(
    mihomo_bin: str, behavior: str, txt_path: Path, mrs_path: Path
) -> None:
    mrs_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [mihomo_bin, "convert-ruleset", behavior, "text", str(txt_path), str(mrs_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"mihomo convert-ruleset 失败 ({' '.join(cmd)}):\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    if not mrs_path.is_file() or mrs_path.stat().st_size == 0:
        raise RuntimeError(f"生成的 MRS 文件为空：{mrs_path}")


def is_lan_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    nets = LAN_V4_NETS if ip_obj.version == 4 else LAN_V6_NETS
    return any(ip_obj in n for n in nets)


def match_domain_in_sets(domain: str, exact: Set[str], suffix: Set[str]) -> bool:
    if domain in exact:
        return True
    return any(parent in suffix for parent in iter_parent_suffixes(domain, include_self=True))


def match_classical_line(
    line: str, domain: Optional[str], process_name: Optional[str]
) -> bool:
    parts = line.split(",")
    rtype = parts[0]
    val = parts[1] if len(parts) > 1 else ""
    if rtype == "DOMAIN-KEYWORD" and domain:
        return val.lower() in domain
    if rtype == "PROCESS-NAME" and process_name:
        return process_name.lower() == val.lower()
    if rtype == "DOMAIN-WILDCARD" and domain:
        regex = "^" + re.escape(val.lower()).replace(r"\*", r"[^.]+").replace(r"\+", r".+") + "$"
        return bool(re.match(regex, domain))
    if rtype == "DOMAIN-REGEX" and domain:
        try:
            return bool(re.search(val, domain, re.IGNORECASE))
        except re.error:
            return False
    return False


def verify_equivalence(
    parsed_sources: List[ParsedRuleset],
    compiled_domains: Dict[str, Tuple[Set[str], Set[str]]],
    compiled_classical: Dict[str, List[str]],
    compiled_ip_v4: Dict[str, List[Tuple[int, int]]],
    compiled_ip_v6: Dict[str, List[Tuple[int, int]]],
    overseas_quic_domain: Tuple[Set[str], Set[str]],
) -> Dict[str, int]:
    """
    全量路由等价回归验证：
      对比「原始 27 规则集顺序 Oracle」与「编译后 MRS + 残余 classical + 互斥 IP-CIDR 流水线」
      在全量域名、全量 IP 边界点、全部残余关键词/进程名与典型边界样本上的路由结果，要求 Diff == 0。
    """
    import bisect

    # 1. 为原始 27 源构建快速 IP 区间表，加速全量验证
    orig_v4_intervals: List[List[Tuple[int, int]]] = []
    orig_v6_intervals: List[List[Tuple[int, int]]] = []
    for src in parsed_sources:
        orig_v4_intervals.append(
            merge_intervals([(int(n.network_address), int(n.broadcast_address)) for n in src.v4_nets])
        )
        orig_v6_intervals.append(
            merge_intervals([(int(n.network_address), int(n.broadcast_address)) for n in src.v6_nets])
        )

    def ip_in_intervals(ip_int: int, intervals: List[Tuple[int, int]]) -> bool:
        if not intervals:
            return False
        idx = bisect.bisect_right(intervals, (ip_int, 1 << 130)) - 1
        return idx >= 0 and intervals[idx][0] <= ip_int <= intervals[idx][1]

    # 原始 Oracle：按原始 27 列表精确顺序求值（域名 / 进程名场景）
    def eval_orig_domain(domain: Optional[str], process_name: Optional[str] = None) -> str:
        # 阶段 A
        for src in parsed_sources:
            if src.stage != "lan":
                continue
            if domain and match_domain_in_sets(domain, src.exact_domains, src.suffix_domains):
                return src.group
            if any(match_classical_line(line, domain, process_name) for line in src.classical_lines):
                return src.group
        # probeBlockRules
        if domain:
            if domain in INLINE_PROBE_EXACT_DOMAINS:
                return INLINE_PROBE_EXACT_DOMAINS[domain]
            for suf, grp in INLINE_PROBE_SUFFIX_DOMAINS.items():
                if domain == suf or domain.endswith("." + suf):
                    return grp
        # 阶段 B -> C -> D
        for stage_name in ("policy", "cnOverride", "cnDirect"):
            for src in parsed_sources:
                if src.stage != stage_name:
                    continue
                if domain and match_domain_in_sets(domain, src.exact_domains, src.suffix_domains):
                    return src.group
                if any(match_classical_line(line, domain, process_name) for line in src.classical_lines):
                    return src.group
        # DOMAIN-SUFFIX,cn,DIRECT
        if domain and (domain == "cn" or domain.endswith(".cn")):
            return "DIRECT"
        # 阶段 E
        for src in parsed_sources:
            if src.stage != "overseas" or src.bucket == "cn_ip":
                continue
            if domain and match_domain_in_sets(domain, src.exact_domains, src.suffix_domains):
                return src.group
            if any(match_classical_line(line, domain, process_name) for line in src.classical_lines):
                return src.group
        return "♾️ Final"

    # 编译后流水线求值（域名 / 进程名场景）
    def eval_compiled_domain(domain: Optional[str], process_name: Optional[str] = None) -> str:
        for bucket_id, stage_name, group in DOMAIN_BUCKETS:
            if stage_name == "policy" and bucket_id == "policy_customip" and domain:
                if domain in INLINE_PROBE_EXACT_DOMAINS:
                    return INLINE_PROBE_EXACT_DOMAINS[domain]
                for suf, grp in INLINE_PROBE_SUFFIX_DOMAINS.items():
                    if domain == suf or domain.endswith("." + suf):
                        return grp
            if stage_name == "overseas" and bucket_id == "overseas_ai":
                if domain and (domain == "cn" or domain.endswith(".cn")):
                    return "DIRECT"
            exact, suffix = compiled_domains[bucket_id]
            if domain and match_domain_in_sets(domain, exact, suffix):
                return group
            if any(match_classical_line(line, domain, process_name) for line in compiled_classical[bucket_id]):
                return group
        return "♾️ Final"

    # 原始 Oracle（纯 IP 连接场景）
    def eval_orig_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
        if is_lan_ip(ip_obj):
            return "DIRECT"
        ip_int = int(ip_obj)
        table = orig_v4_intervals if ip_obj.version == 4 else orig_v6_intervals
        for idx, src in enumerate(parsed_sources):
            if ip_in_intervals(ip_int, table[idx]):
                return src.group
        return "♾️ Final"

    # 编译后流水线求值（纯 IP 连接场景）
    key_to_group = {v: k for k, v in GROUP_KEYS.items()}

    def eval_compiled_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
        if is_lan_ip(ip_obj):
            return "DIRECT"
        ip_int = int(ip_obj)
        table = compiled_ip_v4 if ip_obj.version == 4 else compiled_ip_v6
        matched_groups: List[str] = []
        for gkey in IP_GROUP_ORDER:
            if ip_in_intervals(ip_int, table[gkey]):
                matched_groups.append(key_to_group[gkey])
        if ip_in_intervals(ip_int, table["cn"]):
            matched_groups.append("DIRECT")
        if len(matched_groups) > 1:
            raise AssertionError(f"IP 桶非互斥！{ip_obj} 同时命中 {matched_groups}")
        return matched_groups[0] if matched_groups else "♾️ Final"

    # 2. 构造全量域名测试集
    domain_vectors: Set[str] = {
        "ping0.cc",
        "ipv4.ping0.cc",
        "api.ping0.cc",
        "ipv4.icanhazip.com",
        "ipv4.ip.sb",
        "browser-intake-datadoghq.com",
        "openai.qualtrics.com",
        "www.xiaohongshu.com",
        "xhs.cn",
        "www.baidu.com",
        "chat.openai.com",
        "www.youtube.com",
        "www.google.com",
        "www.apple.com",
        "login.microsoftonline.com",
        "unlisted-random-probe.example",
    }
    for src in parsed_sources:
        domain_vectors.update(src.exact_domains)
        for s in src.suffix_domains:
            domain_vectors.add(s)
            domain_vectors.add(f"v.{s}")

    mismatches: List[str] = []
    for d in domain_vectors:
        expected = eval_orig_domain(d)
        actual = eval_compiled_domain(d)
        if expected != actual:
            mismatches.append(f"[DOMAIN] {d}: orig={expected} != compiled={actual}")
            if len(mismatches) >= 20:
                break

    # 3. 构造全量 IP 测试集（每段取首/中/尾 IP）
    ip_vectors: Set[ipaddress.IPv4Address | ipaddress.IPv6Address] = {
        ipaddress.IPv4Address("192.168.1.1"),
        ipaddress.IPv4Address("10.0.0.1"),
        ipaddress.IPv4Address("1.1.1.1"),
        ipaddress.IPv4Address("8.8.8.8"),
        ipaddress.IPv4Address("223.5.5.5"),
        ipaddress.IPv6Address("::1"),
        ipaddress.IPv6Address("2606:4700:4700::1111"),
    }
    for src in parsed_sources:
        for net in src.v4_nets:
            lo = int(net.network_address)
            hi = int(net.broadcast_address)
            ip_vectors.add(ipaddress.IPv4Address(lo))
            ip_vectors.add(ipaddress.IPv4Address((lo + hi) // 2))
            ip_vectors.add(ipaddress.IPv4Address(hi))
        for net in src.v6_nets:
            lo = int(net.network_address)
            hi = int(net.broadcast_address)
            ip_vectors.add(ipaddress.IPv6Address(lo))
            ip_vectors.add(ipaddress.IPv6Address((lo + hi) // 2))
            ip_vectors.add(ipaddress.IPv6Address(hi))

    if not mismatches:
        for ip_obj in ip_vectors:
            expected = eval_orig_ip(ip_obj)
            actual = eval_compiled_ip(ip_obj)
            if expected != actual:
                mismatches.append(f"[IP] {ip_obj}: orig={expected} != compiled={actual}")
                if len(mismatches) >= 20:
                    break

    # 4. 构造残余关键词与进程名测试集
    kw_count = 0
    proc_count = 0
    if not mismatches:
        seen_kw: Set[str] = set()
        seen_proc: Set[str] = set()
        for src in parsed_sources:
            for line in src.classical_lines:
                parts = line.split(",")
                if len(parts) < 2:
                    continue
                rtype, val = parts[0], parts[1]
                if rtype == "DOMAIN-KEYWORD" and val not in seen_kw:
                    seen_kw.add(val)
                    kw_count += 1
                    test_host = f"test-{val}-probe.example"
                    expected = eval_orig_domain(test_host)
                    actual = eval_compiled_domain(test_host)
                    if expected != actual:
                        mismatches.append(f"[KEYWORD] {test_host}: orig={expected} != compiled={actual}")
                elif rtype == "PROCESS-NAME" and val not in seen_proc:
                    seen_proc.add(val)
                    proc_count += 1
                    expected = eval_orig_domain(None, process_name=val)
                    actual = eval_compiled_domain(None, process_name=val)
                    if expected != actual:
                        mismatches.append(f"[PROCESS] {val}: orig={expected} != compiled={actual}")
                if len(mismatches) >= 20:
                    break
            if len(mismatches) >= 20:
                break

    # 5. 额外校验海外 QUIC 拦截树不包含任何 .cn 或 Stage A-D 域名
    if not mismatches:
        q_exact, q_suffix = overseas_quic_domain
        for d in ("www.baidu.com", "www.xiaohongshu.com", "www.apple.com", "example.cn", "test.gov.cn"):
            if match_domain_in_sets(d, q_exact, q_suffix):
                mismatches.append(f"[QUIC_SAFETY] 国内/前置域名 {d} 不应出现在 overseas_quic.mrs")

    if mismatches:
        detail = "\n  ".join(mismatches)
        raise RuntimeError(f"路由等价回归校验失败（发现 {len(mismatches)}+ 处不一致）：\n  {detail}")

    return {
        "domain_vectors": len(domain_vectors),
        "ip_vectors": len(ip_vectors),
        "keyword_vectors": kw_count,
        "process_vectors": proc_count,
        "diff": 0,
    }


def write_domain_text(exact: Set[str], suffix: Set[str], path: Path) -> int:
    lines: List[str] = []
    for s in sorted(suffix):
        lines.append(f"+.{s}")
    for d in sorted(exact):
        lines.append(d)
    real_count = len(lines)
    if not lines:
        lines.append(SENTINEL_DOMAIN)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return real_count


def write_ip_text(
    v4_intervals: List[Tuple[int, int]],
    v6_intervals: List[Tuple[int, int]],
    path: Path,
) -> int:
    lines = intervals_to_cidrs(v4_intervals, 4) + intervals_to_cidrs(v6_intervals, 6)
    real_count = len(lines)
    if not lines:
        lines.append(SENTINEL_IPCIDR)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return real_count


def write_classical_text(lines: List[str], path: Path) -> int:
    real_count = len(lines)
    out_lines = lines if lines else [SENTINEL_CLASSICAL]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return real_count


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def main() -> None:
    parser = argparse.ArgumentParser(description="离线编译 CustomIP MRS 规则集并执行等价性回归校验")
    parser.add_argument("--repo-root", default=".", help="仓库根目录（用于直接读取本地 Rules/* 文件）")
    parser.add_argument("--out-dir", default="dist", help="编译产物输出目录")
    parser.add_argument("--cache-dir", default=None, help="上次构建的上游缓存目录（外部源拉取失败时回退）")
    parser.add_argument("--mihomo", default="mihomo", help="mihomo 二进制可执行文件路径")
    parser.add_argument("--skip-compile", action="store_true", help="仅生成文本与跑回归校验，跳过 mihomo 编译（本地调试用）")
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    out_dir = Path(args.out_dir).resolve()
    cache_dir = Path(args.cache_dir).resolve() if args.cache_dir else None

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    staging_dir = out_dir / "_staging"
    out_cache_dir = out_dir / "_upstream_cache"
    staging_dir.mkdir(parents=True, exist_ok=True)
    out_cache_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] 并行加载 {len(SOURCES)} 份规则源...")
    raw_texts: Dict[str, str] = {}
    source_origins: Dict[str, str] = {}
    fallback_warnings: List[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(load_one_source, src, repo_root, cache_dir, out_cache_dir): src
            for src in SOURCES
        }
        for fut in concurrent.futures.as_completed(futures):
            src_id, origin, text = fut.result()
            raw_texts[src_id] = text
            source_origins[src_id] = origin
            if origin.startswith("cache_fallback"):
                fallback_warnings.append(f"{src_id}: {origin}")

    # 按 SOURCES 原始顺序解析全部规则源
    print("[2/5] 解析与分类规则条目...")
    parsed_sources: List[ParsedRuleset] = []
    total_raw_rules = 0
    for src in SOURCES:
        src_id = str(src["id"])
        p = parse_ruleset_text(
            raw_texts[src_id],
            source_id=src_id,
            bucket=str(src["bucket"]),
            group=str(src["group"]),
            stage=str(src["stage"]),
        )
        parsed_sources.append(p)
        total_raw_rules += p.raw_line_count
        print(
            f"  - {src_id:<18} ({source_origins[src_id][:24]:<24}) | "
            f"raw={p.raw_line_count:<6} dom={len(p.exact_domains)+len(p.suffix_domains):<6} "
            f"ip={len(p.v4_nets)+len(p.v6_nets):<5} cls={len(p.classical_lines):<3} ign={p.ignored_count}"
        )

    # 合并连续同目标桶并执行桶内 + 跨阶段无损修剪
    print("[3/5] 合并去重域名桶与计算两两互斥 IP-CIDR 差集...")
    bucket_raw_exact: Dict[str, Set[str]] = {b[0]: set() for b in DOMAIN_BUCKETS}
    bucket_raw_suffix: Dict[str, Set[str]] = {b[0]: set() for b in DOMAIN_BUCKETS}
    bucket_classical: Dict[str, List[str]] = {b[0]: [] for b in DOMAIN_BUCKETS}
    bucket_classical_seen: Dict[str, Set[str]] = {b[0]: set() for b in DOMAIN_BUCKETS}

    for p in parsed_sources:
        if p.bucket == "cn_ip":
            continue
        bucket_raw_exact[p.bucket].update(p.exact_domains)
        bucket_raw_suffix[p.bucket].update(p.suffix_domains)
        for line in p.classical_lines:
            if line not in bucket_classical_seen[p.bucket]:
                bucket_classical_seen[p.bucket].add(line)
                bucket_classical[p.bucket].append(line)

    compiled_domains: Dict[str, Tuple[Set[str], Set[str]]] = {}
    covered_exact: Set[str] = set()
    covered_suffix: Set[str] = set()

    for bucket_id, stage_name, _ in DOMAIN_BUCKETS:
        if stage_name == "policy" and bucket_id == "policy_customip":
            covered_exact.update(INLINE_PROBE_EXACT_DOMAINS.keys())
            covered_suffix.update(INLINE_PROBE_SUFFIX_DOMAINS.keys())
        if stage_name == "overseas" and bucket_id == "overseas_ai":
            covered_suffix.add("cn")

        exact, suffix = prune_intra_bucket_domains(
            bucket_raw_exact[bucket_id], bucket_raw_suffix[bucket_id]
        )
        exact, suffix = prune_shadowed_domains(exact, suffix, covered_exact, covered_suffix)
        compiled_domains[bucket_id] = (exact, suffix)
        covered_exact.update(exact)
        covered_suffix.update(suffix)

    # 生成零 DNS 海外 QUIC 拦截域名树（纯海外代理桶并集）
    quic_raw_exact: Set[str] = set()
    quic_raw_suffix: Set[str] = set()
    for b_id in OVERSEAS_QUIC_BUCKETS:
        ex, sf = compiled_domains[b_id]
        quic_raw_exact.update(ex)
        quic_raw_suffix.update(sf)
    overseas_quic_domain = prune_intra_bucket_domains(quic_raw_exact, quic_raw_suffix)

    # 按 27 规则源严格优先级计算跨阶段两两互斥 IP-CIDR 集合
    compiled_ip_v4: Dict[str, List[Tuple[int, int]]] = {k: [] for k in IP_GROUP_ORDER + ["cn"]}
    compiled_ip_v6: Dict[str, List[Tuple[int, int]]] = {k: [] for k in IP_GROUP_ORDER + ["cn"]}
    claimed_v4: List[Tuple[int, int]] = []
    claimed_v6: List[Tuple[int, int]] = []

    for p in parsed_sources:
        target_key = "cn" if p.bucket == "cn_ip" else GROUP_KEYS[p.group]
        if p.v4_nets:
            inc_v4 = merge_intervals(
                [(int(n.network_address), int(n.broadcast_address)) for n in p.v4_nets]
            )
            rem_v4 = subtract_intervals(inc_v4, claimed_v4)
            if rem_v4:
                compiled_ip_v4[target_key] = merge_intervals(compiled_ip_v4[target_key] + rem_v4)
                claimed_v4 = merge_intervals(claimed_v4 + rem_v4)
        if p.v6_nets:
            inc_v6 = merge_intervals(
                [(int(n.network_address), int(n.broadcast_address)) for n in p.v6_nets]
            )
            rem_v6 = subtract_intervals(inc_v6, claimed_v6)
            if rem_v6:
                compiled_ip_v6[target_key] = merge_intervals(compiled_ip_v6[target_key] + rem_v6)
                claimed_v6 = merge_intervals(claimed_v6 + rem_v6)

    # 执行全量路由等价回归验证（Diff != 0 直接抛错中断）
    print("[4/5] 执行全量路由等价回归校验...")
    verify_stats = verify_equivalence(
        parsed_sources=parsed_sources,
        compiled_domains=compiled_domains,
        compiled_classical=bucket_classical,
        compiled_ip_v4=compiled_ip_v4,
        compiled_ip_v6=compiled_ip_v6,
        overseas_quic_domain=overseas_quic_domain,
    )
    print(
        f"  校验通过 (Diff = 0) | "
        f"域名向量={verify_stats['domain_vectors']} | IP向量={verify_stats['ip_vectors']} | "
        f"关键词={verify_stats['keyword_vectors']} | 进程={verify_stats['process_vectors']}"
    )

    # 写出残余 classical 文件与编译 MRS 二进制文件
    print("[5/5] 输出编译产物...")
    manifest_files: Dict[str, Dict[str, object]] = {}
    total_compiled_domain = 0
    total_compiled_ip = 0
    total_compiled_classical = 0

    domain_out_dir = out_dir / "domain"
    ip_out_dir = out_dir / "ip"
    classical_out_dir = out_dir / "classical"

    # 18 个业务域名 MRS + 18 个残余 classical
    for bucket_id, _, group in DOMAIN_BUCKETS:
        ex, sf = compiled_domains[bucket_id]
        dom_txt = staging_dir / "domain" / f"{bucket_id}.txt"
        dom_mrs = domain_out_dir / f"{bucket_id}.mrs"
        dom_cnt = write_domain_text(ex, sf, dom_txt)
        total_compiled_domain += dom_cnt
        if not args.skip_compile:
            compile_mrs(args.mihomo, "domain", dom_txt, dom_mrs)
            manifest_files[f"domain/{bucket_id}.mrs"] = {
                "group": group,
                "rules": dom_cnt,
                "bytes": dom_mrs.stat().st_size,
                "sha256": sha256_file(dom_mrs),
            }

        cls_path = classical_out_dir / f"{bucket_id}.list"
        cls_cnt = write_classical_text(bucket_classical[bucket_id], cls_path)
        total_compiled_classical += cls_cnt
        manifest_files[f"classical/{bucket_id}.list"] = {
            "group": group,
            "rules": cls_cnt,
            "bytes": cls_path.stat().st_size,
            "sha256": sha256_file(cls_path),
        }

    # 零 DNS 海外 QUIC 域名 MRS
    quic_txt = staging_dir / "domain" / "overseas_quic.txt"
    quic_mrs = domain_out_dir / "overseas_quic.mrs"
    quic_cnt = write_domain_text(overseas_quic_domain[0], overseas_quic_domain[1], quic_txt)
    if not args.skip_compile:
        compile_mrs(args.mihomo, "domain", quic_txt, quic_mrs)
        manifest_files["domain/overseas_quic.mrs"] = {
            "group": "REJECT(UDP/443)",
            "rules": quic_cnt,
            "bytes": quic_mrs.stat().st_size,
            "sha256": sha256_file(quic_mrs),
        }

    # 11 个互斥 IP-CIDR MRS
    key_to_group = {v: k for k, v in GROUP_KEYS.items()}
    key_to_group["cn"] = "DIRECT(ChinaIp)"
    for ip_key in IP_GROUP_ORDER + ["cn"]:
        ip_txt = staging_dir / "ip" / f"{ip_key}.txt"
        ip_mrs = ip_out_dir / f"{ip_key}.mrs"
        ip_cnt = write_ip_text(compiled_ip_v4[ip_key], compiled_ip_v6[ip_key], ip_txt)
        total_compiled_ip += ip_cnt
        if not args.skip_compile:
            compile_mrs(args.mihomo, "ipcidr", ip_txt, ip_mrs)
            manifest_files[f"ip/{ip_key}.mrs"] = {
                "group": key_to_group[ip_key],
                "rules": ip_cnt,
                "bytes": ip_mrs.stat().st_size,
                "sha256": sha256_file(ip_mrs),
            }

    # 清理临时 staging 目录，仅保留最终发布产物与上游缓存
    shutil.rmtree(staging_dir, ignore_errors=True)

    manifest = {
        "builtAtUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "sources": len(SOURCES),
            "rawRulesTotal": total_raw_rules,
            "compiledDomainRules": total_compiled_domain,
            "compiledIpCidrs": total_compiled_ip,
            "residualClassicalRules": total_compiled_classical,
            "overseasQuicDomains": quic_cnt,
        },
        "verification": verify_stats,
        "fallbackWarnings": fallback_warnings,
        "files": manifest_files,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"\n构建完成 | 原始总规则={total_raw_rules} -> "
        f"MRS域名={total_compiled_domain}, MRS IP段={total_compiled_ip}, "
        f"残余classical={total_compiled_classical}"
    )
    if fallback_warnings:
        print("上游缓存回退警告：")
        for w in fallback_warnings:
            print(f"  - {w}")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        print(f"[ERROR] {err}", file=sys.stderr)
        sys.exit(1)