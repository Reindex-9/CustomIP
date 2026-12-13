import argparse
import concurrent.futures
import datetime
import json
import math
import os
import re
import sqlite3
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# =================== 版本信息 =================
# v1.0 2026-12-13  阶段0前置并发粗筛、多静态 IP 独立选择器并行（单 IP 严格并发=1）、分层采样与无偏相对分校准、主线程串行写库
# v0.5 2026-12-05  订阅名透传 + 交集双层隔离、--only-main 安全拒止、全局单锁、全超时/断连熔断、PUT 容错与本地隐私配置分离
# v0.4 2026-12-05  支持多客户端配置与自动探测、单机场/专属客户端数据工作区隔离
# v0.3 2026-12-02  适配 Scripts v3.4.2 与 Worker/KV 私密配置严格 JSON 导出
# v0.2 2026-11-26  适配 Scripts v3.3 多静态 IP、达标全量导出与双端格式化输出

# ================= 客户端连接与隔离默认模板（推荐用 --init-config 生成本地隐私文件覆盖） =================
# 说明：
#   - 优先自动加载 results/bench_config.local.json（次选同目录 bench_config.local.json），避免把真实密钥/机场名提交到 Git
#   - 换专属客户端或改端口时，直接修改本地 bench_config.local.json（或下方 CLIENTS）即可，无需改远程 Worker
#   - profile 填 None 表示主聚合库 results/；填名称则隔离到 results/profiles/<名称>/，不污染主库
CLIENTS = [
    {
        "name": "verge",
        "controller": "http://127.0.0.1:9097",
        "secret": "set-your-secret",
        "profile": None,          # 主聚合库：results/
        "airport": None,
    },
    {
        "name": "exclusive",
        "controller": "http://127.0.0.1:9090",
        "secret": "",             # 若专属客户端开启了外部控制密钥，填在这里
        "profile": "exclusive",   # 隔离目录：results/profiles/exclusive/（建议改成实际机场名）
        "airport": "专属机场",     # 建议改成实际机场名，避免入库标记为「未标注机场」
    },
]

# 允许写入主聚合库 results/ 的订阅名称白名单（配合 Scripts.js 透传的客户端订阅名，不区分大小写）
# 强烈建议在 bench_config.local.json 中填入你的聚合订阅名，如 ["聚合订阅"]；
# 只要当前订阅名不在白名单内，无论节点名带什么分类前缀或主库是否冷启动，一律强制隔离。
MAIN_SUBSCRIPTION_NAMES = []

# 当未配置 MAIN_SUBSCRIPTION_NAMES 或客户端未透传订阅名时，启用兜底隔离保护：
# 若当前仅检测到 1 家机场，或与「主库已有机场 ∪ KNOWN_AIRPORTS」交集不足 2 家，自动转存独立工作区（加 --force-main 可强制写主库）
AUTO_ISOLATE_SINGLE_AIRPORT = True

# ================= 基础测速参数区 =================
PROBE_GROUP_PREFIX = "🧪 测速前置|"        # Scripts v4.0.0+ 单 IP 独立前置选择器前缀（支持跨 IP 并行）
LEGACY_PROBE_GROUP = "🧪 测速前置"         # 兼容 Scripts v3.5.0 及以下共享前置选择器（自动降级串行）
PROBE_PROXY_PREFIX = "🧪 静态测速探针|"
PROFILE_MARKER_PREFIX = "🧪 订阅标识|"

TEST_URL = "https://www.gstatic.com/generate_204"
EXPECTED_STATUS = "204"
TIMEOUT_MS = 5000                         # 单次静态链式测速超时（毫秒）

# 阶段 0 前置并发粗筛参数（仅直测机场节点自身，完全不触碰静态 IP，快速剔除死节点）
ENABLE_PHASE0_PRESCREEN = True
PRESCREEN_WORKERS = 24                    # 机场节点直连探测并发数
PRESCREEN_TIMEOUT_MS = 3500               # 前置节点自身超时阈值（毫秒）

# 测速候选初筛（留空 [] 测全量；可按需在此排除高倍率专线，如 EXCLUDE_KEYWORDS = ["3x", "5x", "IEPL"]）
INCLUDE_KEYWORDS = []
EXCLUDE_KEYWORDS = []

# 已知机场规范名（优先精准匹配，并参与兜底交集校验）
KNOWN_AIRPORTS = []

# 机场别名映射（旧名 -> 规范名）：机场改名或换缩写后自动合并历史记录
AIRPORT_ALIASES = {}

DEFAULT_AIRPORT = "未标注机场"             # 单机场订阅且未传 --airport 时的默认归属名

# 测速节奏、熔断与两阶段复测参数（单个静态 IP 内严格并发=1，降低静态 IP 风控风险）
SLEEP_BETWEEN_NODES = 0.30                # 同一静态 IP 两次探测间的最小休眠间隔（秒）
SWITCH_SETTLE_SEC = 0.08                  # 切换隐藏前置后等待（秒）
TOP_N_VERIFY = 15                         # 第一阶段胜出后进入第二阶段复测的候选数
VERIFY_ROUNDS = 3                         # 第二阶段交叉复测轮数
MAX_CONSECUTIVE_CONN_ERRORS = 5           # 连续无法连接外部控制接口达到该次数即熔断中止，不写库

# 分层采样参数（按历史置信度将有限静态 IP 探测预算集中到核心与决策边界，可用 --full 强制全测）
ENABLE_STRATIFIED_SAMPLING = True
STRATIFIED_MIN_RUNS = 3                   # 某静态 IP 历史满 3 轮后启用分层采样（冷启动期全量积累基准）
STRATIFIED_MIN_ALIVE_NODES = 35           # 存活节点数超过该值才启用分层采样
STRATIFIED_NEW_NODE_RUNS = 3              # 历史不足 3 次的新节点归入核心层每轮必测
STRATIFIED_CORE_TOP_N = 30                # 单静态 IP 历史榜前 30 名归入核心层每轮必测
STRATIFIED_PER_AIRPORT_MIN = 3            # 每家机场至少保留前 3 个存活节点在核心层，防小机场饥饿
STRATIFIED_BOUNDARY_RATIO = 1.15          # 接近达标阈值 1.15 倍以内的边界节点归入核心层
STRATIFIED_OBS_MIN_AVAIL = 0.30           # 观察层最低历史可用率
STRATIFIED_OBS_INTERVAL_HOURS = 10.0      # 观察层节点间隔 >= 10 小时（约隔轮）复查
STRATIFIED_OBS_MAX_PER_RUN = 25           # 单轮最多抽测观察层节点数（按最久未测优先，平滑耗时）
STRATIFIED_COLD_INTERVAL_HOURS = 48.0     # 冷宫层（长期失败/极端绕路）间隔 >= 48 小时复苏抽测
STRATIFIED_COLD_MAX_PER_RUN = 10          # 单轮最多抽测冷宫层节点数（按最久未测优先）

# 历史评分算法参数（单 IP 历史分单位近似毫秒，越低越好）
HALF_LIFE_IP_DAYS = 14.0                  # 单静态 IP 历史半衰期（天）
HALF_LIFE_GLOBAL_DAYS = 21.0              # 跨 IP 通用底座历史半衰期（天）
PEAK_WEIGHT = 1.4                         # 晚高峰（19:30-23:30）批次权重
NORMAL_WEIGHT = 1.0                       # 非晚高峰批次权重
BAYES_PRIOR_M = 1.0                       # 贝叶斯平滑先验权重（防止新节点仅测 1 次偶然偏快直接霸榜）
FAIL_PENALTY_MS = 400.0                   # 部分丢包折算延迟惩罚
ALL_FAIL_SCORE_MS = 1500.0                # 全超时等效惩罚分
PHASE1_JITTER_FLOOR_MS = 15.0             # 第一阶段单次测速的保守抖动修正

# 达标筛选与前端排序参数（导出 nodes 本身不设总上限，由客户端按前 15 个截断显示）
# 达标条件：历史可用率 >= 70% 且 历史分 <= min(650, max(榜首分 * 1.30, 榜首分 + 60))
MIN_HISTORY_AVAIL = 0.70                  # 达标最低历史可用率
QUALIFY_SCORE_RATIO = 1.30                # 相对榜首分的倍数宽容上限（适配欧美等高延迟 IP）
QUALIFY_SCORE_ADD_MS = 60.0               # 相对榜首分的绝对宽容值（适配港日等低延迟 IP）
QUALIFY_MAX_SCORE_MS = 650.0              # 达标历史分绝对封顶（防整体网络劣化时矮子里拔将军）
DISPLAY_TOP_LIMIT = 15                    # 客户端面板单组显示上限（用于规划前 15 位的跨机场均衡）
DISPLAY_SOFT_CAP_PER_AIRPORT = 5          # >=3 家机场时，前 15 展示位中单机场软上限（超出部分排至 16+ 位，不丢弃）

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "results")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 全局单锁路径：整机同一时刻只允许一个测速进程运行，防止多进程并发撞击同一静态 IP
GLOBAL_LOCK_PATH = os.path.join(OUTPUT_DIR, ".bench.lock")

# 本地隐私配置文件查找顺序（results/ 目录默认在 .gitignore 内，避免密钥误提交）
LOCAL_CONFIG_CANDIDATES = [
    os.path.join(OUTPUT_DIR, "bench_config.local.json"),
    os.path.join(SCRIPT_DIR, "bench_config.local.json"),
]
# ==============================================

THREAD_LOCAL = threading.local()
PRINT_LOCK = threading.Lock()

FLAG_RE = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}")
LEADING_FLAGS_RE = re.compile(r"^(?:[\U0001F1E6-\U0001F1FF]{2}|\s)+")

# 地名与常见线路词白名单，防止单机场订阅把地区词误识别为机场前缀
NON_AIRPORT_TOKENS = {
    "香港", "台湾", "台灣", "澳门", "澳門", "日本", "东京", "大阪", "新加坡", "狮城",
    "美国", "美國", "洛杉矶", "西雅图", "圣何塞", "纽约", "芝加哥", "凤凰城", "俄勒冈", "弗吉尼亚",
    "韩国", "韓國", "首尔", "英国", "英國", "伦敦", "德国", "德國", "法兰克福", "法国", "法國", "巴黎",
    "荷兰", "荷蘭", "意大利", "加拿大", "土耳其", "阿根廷", "印度", "巴西", "尼日利亚", "菲律宾",
    "印尼", "马来西亚", "泰国", "越南", "乌克兰", "埃及", "巴基斯坦", "俄罗斯", "澳大利亚", "澳洲",
    "深港", "沪港", "京港", "沪日", "京日", "苏日", "广日", "川日", "沪美",
    "HK", "TW", "MO", "JP", "SG", "US", "KR", "UK", "GB", "DE", "FR", "IT", "NL", "CA",
    "TR", "AR", "IN", "BR", "NG", "PH", "ID", "MY", "TH", "VN", "UA", "EG", "PK", "RU", "AU",
    "IEPL", "IPLC", "BGP", "GIA", "CN2", "V1", "V2", "V3", "PRO", "VIP", "STD", "LITE",
    "DIRECT", "AUTO", "PROXY", "IPV4", "IPV6", "UDP", "TCP", "TLS", "WS", "GRPC"
}


def get_http_opener():
    """线程隔离的直连 Opener，强制绕过系统代理防止访问 127.0.0.1 控制接口进入 Clash 环路。"""
    opener = getattr(THREAD_LOCAL, "opener", None)
    if opener is None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        THREAD_LOCAL.opener = opener
    return opener


def log_print(*args, **kwargs):
    """线程安全控制台输出，避免多静态 IP 并行测速时日志行交错。"""
    with PRINT_LOCK:
        print(*args, **kwargs, flush=True)


def load_local_config():
    """加载本地隐私配置文件（如存在），覆盖默认客户端密钥、订阅白名单、机场映射与可选调优参数。"""
    global CLIENTS, MAIN_SUBSCRIPTION_NAMES, AUTO_ISOLATE_SINGLE_AIRPORT
    global KNOWN_AIRPORTS, AIRPORT_ALIASES, INCLUDE_KEYWORDS, EXCLUDE_KEYWORDS
    global ENABLE_PHASE0_PRESCREEN, PRESCREEN_WORKERS, ENABLE_STRATIFIED_SAMPLING

    for cfg_path in LOCAL_CONFIG_CANDIDATES:
        if not os.path.isfile(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            raise RuntimeError(f"读取本地配置文件失败 ({cfg_path})：{e}")

        if not isinstance(data, dict):
            raise RuntimeError(f"本地配置文件根节点必须为 JSON 对象：{cfg_path}")

        if isinstance(data.get("CLIENTS"), list) and data["CLIENTS"]:
            CLIENTS = data["CLIENTS"]
        if isinstance(data.get("MAIN_SUBSCRIPTION_NAMES"), list):
            MAIN_SUBSCRIPTION_NAMES = [str(x).strip() for x in data["MAIN_SUBSCRIPTION_NAMES"] if str(x).strip()]
        if isinstance(data.get("AUTO_ISOLATE_SINGLE_AIRPORT"), bool):
            AUTO_ISOLATE_SINGLE_AIRPORT = data["AUTO_ISOLATE_SINGLE_AIRPORT"]
        if isinstance(data.get("KNOWN_AIRPORTS"), list):
            KNOWN_AIRPORTS = [str(x).strip() for x in data["KNOWN_AIRPORTS"] if str(x).strip()]
        if isinstance(data.get("AIRPORT_ALIASES"), dict):
            AIRPORT_ALIASES = {str(k).strip(): str(v).strip() for k, v in data["AIRPORT_ALIASES"].items()}
        if isinstance(data.get("INCLUDE_KEYWORDS"), list):
            INCLUDE_KEYWORDS = [str(x) for x in data["INCLUDE_KEYWORDS"] if str(x)]
        if isinstance(data.get("EXCLUDE_KEYWORDS"), list):
            EXCLUDE_KEYWORDS = [str(x) for x in data["EXCLUDE_KEYWORDS"] if str(x)]
        if isinstance(data.get("ENABLE_PHASE0_PRESCREEN"), bool):
            ENABLE_PHASE0_PRESCREEN = data["ENABLE_PHASE0_PRESCREEN"]
        if isinstance(data.get("PRESCREEN_WORKERS"), int) and data["PRESCREEN_WORKERS"] > 0:
            PRESCREEN_WORKERS = data["PRESCREEN_WORKERS"]
        if isinstance(data.get("ENABLE_STRATIFIED_SAMPLING"), bool):
            ENABLE_STRATIFIED_SAMPLING = data["ENABLE_STRATIFIED_SAMPLING"]
        return cfg_path
    return None


def handle_init_config():
    """在 results/ 目录生成本地隐私配置模板，避免把密钥写入公开源码。"""
    target_path = LOCAL_CONFIG_CANDIDATES[0]
    if os.path.isfile(target_path):
        print(f"本地配置文件已存在，未覆盖：{target_path}")
        return

    template = {
        "CLIENTS": CLIENTS,
        "MAIN_SUBSCRIPTION_NAMES": [],
        "AUTO_ISOLATE_SINGLE_AIRPORT": AUTO_ISOLATE_SINGLE_AIRPORT,
        "KNOWN_AIRPORTS": KNOWN_AIRPORTS,
        "AIRPORT_ALIASES": AIRPORT_ALIASES,
        "INCLUDE_KEYWORDS": INCLUDE_KEYWORDS,
        "EXCLUDE_KEYWORDS": EXCLUDE_KEYWORDS,
    }
    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(template, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"已生成本地隐私配置模板：{target_path}")
    print("请在该文件中填写各客户端真实 secret、端口及 MAIN_SUBSCRIPTION_NAMES（聚合订阅名）。")


def sanitize_profile_name(name):
    """将工作区名规范为合法目录名。"""
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("._")
    return s or "isolated"


def resolve_workspace_paths(profile_name=None):
    """根据工作区名解析数据库与导出文件路径；None/main/default 对应主目录 results/。"""
    raw = str(profile_name or "").strip()
    is_main = (not raw) or (raw.lower() in ("main", "default"))
    if is_main:
        work_dir = OUTPUT_DIR
        label = "main (主聚合库)"
        safe_name = "main"
    else:
        safe_name = sanitize_profile_name(raw)
        work_dir = os.path.join(OUTPUT_DIR, "profiles", safe_name)
        label = f"profile:{safe_name}"

    os.makedirs(work_dir, exist_ok=True)
    return {
        "name": safe_name,
        "label": label,
        "is_main": is_main,
        "dir": work_dir,
        "db": os.path.join(work_dir, "static_chain_history.db"),
        "yaml": os.path.join(work_dir, "latest_recommendation.yaml"),
        "json": os.path.join(work_dir, "latest_recommendation_worker.json"),
    }


def list_existing_profiles():
    """列出 results/profiles/ 下已落库的隔离工作区名称。"""
    profiles_root = os.path.join(OUTPUT_DIR, "profiles")
    if not os.path.isdir(profiles_root):
        return []
    found = []
    for entry in sorted(os.listdir(profiles_root)):
        db_file = os.path.join(profiles_root, entry, "static_chain_history.db")
        if os.path.isfile(db_file):
            found.append(entry)
    return found


def get_db_canonical_airports(db_path):
    """返回指定历史库中已记录的规范机场名集合（不含默认占位机场名）。"""
    if not os.path.isfile(db_path):
        return set()
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT DISTINCT airport FROM samples").fetchall()
        airports = {canonicalize_airport(r[0]) for r in rows if r and r[0]}
        airports.discard(DEFAULT_AIRPORT)
        return airports
    except sqlite3.Error:
        return set()
    finally:
        if conn is not None:
            conn.close()


def canonicalize_airport(name):
    """按 AIRPORT_ALIASES 将机场名映射为规范名，支持多级链式别名。"""
    cur = str(name or "").strip() or DEFAULT_AIRPORT
    seen = set()
    while cur in AIRPORT_ALIASES and cur not in seen:
        seen.add(cur)
        nxt = str(AIRPORT_ALIASES[cur]).strip()
        if not nxt:
            break
        cur = nxt
    return cur


def get_aliases_for_canonical(canonical_airport):
    """返回映射到指定规范机场名的全部旧别名集合（用于核心节点名剥离）。"""
    aliases = set()
    for old_name in AIRPORT_ALIASES.keys():
        if canonicalize_airport(old_name) == canonical_airport:
            aliases.add(str(old_name).strip())
    return aliases


def extract_core_name(node_name, raw_airport, canonical_airport):
    """剥离机场前缀与国旗，提取稳定核心名，使节点在换前缀或单/聚合订阅互切时能延续历史记录。"""
    s = LEADING_FLAGS_RE.sub("", node_name).strip()

    tokens = set()
    for t in (raw_airport, canonical_airport, *get_aliases_for_canonical(canonical_airport)):
        t_clean = str(t or "").strip()
        if t_clean and t_clean != DEFAULT_AIRPORT:
            tokens.add(t_clean)

    for tok in sorted(tokens, key=len, reverse=True):
        esc = re.escape(tok)
        m_bracket = re.match(rf"^[\[\【「(]\s*{esc}\s*[\]\】」)][\s|｜:：/·\-_]*", s)
        if m_bracket:
            s = s[m_bracket.end():].strip()
            break
        m_bare = re.match(rf"^{esc}[\s|｜:：/·\-_]*", s)
        if m_bare:
            s = s[m_bare.end():].strip()
            break

    s = FLAG_RE.sub("", s)
    s = re.sub(r"\s*·\s*", "·", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if s else node_name.strip()


def make_node_key(node_name, raw_airport, canonical_airport=None):
    """构造稳定节点主键（规范机场名::国旗::核心节点名），用于历史评分归并。"""
    canon = canonical_airport if canonical_airport is not None else canonicalize_airport(raw_airport)
    flag_match = FLAG_RE.search(node_name)
    flag = flag_match.group(0) if flag_match else ""
    core = extract_core_name(node_name, raw_airport, canon)
    return f"{canon}::{flag}::{core}"


def api_request(client, method, path, body=None, timeout=10):
    controller = str(client["controller"]).rstrip("/")
    secret = str(client.get("secret") or "")
    url = f"{controller}{path}"
    headers = {}
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with get_http_opener().open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, json.loads(raw) if raw else None


def find_configured_client(name):
    target = str(name or "").strip().lower()
    for c in CLIENTS:
        if str(c.get("name") or "").strip().lower() == target:
            return dict(c)
    return None


def probe_client(client, timeout=2.0):
    """
    探测单个客户端是否在线、鉴权通过且已加载 Scripts.js 测速探针与订阅标识。
    同时兼容 Scripts v4.0.0（单 IP 独立前置选择器）与旧版（共享 🧪 测速前置）。
    """
    try:
        _, all_proxies_resp = api_request(client, "GET", "/proxies", timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, [], [], None, f"鉴权失败 (HTTP {e.code}，请检查对应 secret)"
        return False, [], [], None, f"接口返回异常状态码 (HTTP {e.code})"
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, [], [], None, "未运行或外部控制端口不可达"

    proxies_dict = (all_proxies_resp or {}).get("proxies", {})
    raw_probes = []
    subscription_name = None

    for pname in proxies_dict.keys():
        if pname.startswith(PROFILE_MARKER_PREFIX):
            val = pname[len(PROFILE_MARKER_PREFIX):].strip()
            if val and subscription_name is None:
                subscription_name = val
            continue
        if not pname.startswith(PROBE_PROXY_PREFIX):
            continue
        rest = pname[len(PROBE_PROXY_PREFIX):].strip()
        if "|" in rest:
            display_name, static_ip = rest.split("|", 1)
            display_name = display_name.strip() or static_ip.strip()
            static_ip = static_ip.strip()
        else:
            display_name = rest
            static_ip = rest
        raw_probes.append({
            "name": display_name,
            "static_ip": static_ip,
            "proxy_name": pname,
        })

    if not raw_probes:
        return False, [], [], subscription_name, f"已连接，但未找到前缀为「{PROBE_PROXY_PREFIX}」的探针（请确认已启用 Scripts.js 且填好静态 IP）"

    legacy_group_info = proxies_dict.get(LEGACY_PROBE_GROUP)
    has_legacy_group = bool(legacy_group_info and isinstance(legacy_group_info.get("all"), list))

    probes = []
    all_nodes = None
    for p in raw_probes:
        dedicated_name = f"{PROBE_GROUP_PREFIX}{p['static_ip']}"
        dedicated_info = proxies_dict.get(dedicated_name)
        if dedicated_info and isinstance(dedicated_info.get("all"), list):
            p["probe_group"] = dedicated_name
            p["isolated"] = True
            if all_nodes is None:
                all_nodes = dedicated_info.get("all", [])
            probes.append(p)
        elif has_legacy_group:
            p["probe_group"] = LEGACY_PROBE_GROUP
            p["isolated"] = False
            if all_nodes is None:
                all_nodes = legacy_group_info.get("all", [])
            probes.append(p)

    if not probes or all_nodes is None:
        return False, [], [], subscription_name, f"已连接，但未找到匹配的隐藏前置选择器（{PROBE_GROUP_PREFIX}<key> 或 {LEGACY_PROBE_GROUP}）"

    return True, probes, all_nodes, subscription_name, None


def resolve_active_client(args, allow_interactive=True):
    """解析并连接目标 Mihomo 客户端，返回 (client_dict, probes, all_nodes, subscription_name)。"""
    if args.controller:
        ctrl = args.controller.strip().rstrip("/")
        secret = args.secret
        if secret is None:
            matched = next(
                (c for c in CLIENTS if str(c.get("controller") or "").strip().rstrip("/") == ctrl),
                None,
            )
            secret = matched.get("secret", "") if matched else ""
        client = {
            "name": "custom",
            "controller": ctrl,
            "secret": secret,
            "profile": None,
            "airport": None,
        }
        ok, probes, all_nodes, sub_name, err = probe_client(client, timeout=5.0)
        if not ok:
            raise RuntimeError(f"连接 {ctrl} 失败：{err}")
        return client, probes, all_nodes, sub_name

    if args.client:
        client = find_configured_client(args.client)
        if not client:
            valid = ", ".join(c["name"] for c in CLIENTS)
            raise RuntimeError(f"未在 CLIENTS 中找到客户端「{args.client}」，可选值：{valid}")
        if args.secret is not None:
            client["secret"] = args.secret
        ok, probes, all_nodes, sub_name, err = probe_client(client, timeout=5.0)
        if not ok:
            raise RuntimeError(f"连接客户端 {client['name']} ({client['controller']}) 失败：{err}")
        return client, probes, all_nodes, sub_name

    # 未显式指定时按 CLIENTS 顺序自动探测；--only-main 模式下仅探测未绑定隔离目录的主客户端
    pool = [c for c in CLIENTS if not c.get("profile")] if args.only_main else CLIENTS
    ready = []
    diagnostics = []
    for cfg in pool:
        client = dict(cfg)
        if args.secret is not None:
            client["secret"] = args.secret
        ok, probes, all_nodes, sub_name, err = probe_client(client, timeout=2.0)
        if ok:
            ready.append((client, probes, all_nodes, sub_name))
        else:
            diagnostics.append(f"  - {client['name']} ({client['controller']}): {err}")

    if not ready:
        detail = "\n".join(diagnostics) if diagnostics else "  （无符合条件的客户端配置）"
        raise RuntimeError(
            "未探测到可用客户端，请确认目标客户端已启动且外部控制端口与 CLIENTS 配置一致：\n" + detail
        )

    if len(ready) == 1 or not allow_interactive or not sys.stdin.isatty():
        return ready[0]

    print("同时检测到多个在线客户端：")
    for idx, (c, probes, all_nodes, sub_name) in enumerate(ready, 1):
        prof_tag = f"隔离库: {c['profile']}" if c.get("profile") else "主聚合库"
        sub_tag = f" | 订阅: {sub_name}" if sub_name else ""
        print(f"  {idx}. {c['name']} ({c['controller']}) | {prof_tag}{sub_tag} | 探针 {len(probes)} 个 / 节点 {len(all_nodes)} 个")

    try:
        ans = input("\n请选择客户端编号（直接回车默认 1，0/q 取消）: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
        sys.exit(0)

    if not ans:
        return ready[0]
    if ans in ("0", "q", "quit", "exit"):
        print("已取消。")
        sys.exit(0)
    if ans.isdigit() and 1 <= int(ans) <= len(ready):
        return ready[int(ans) - 1]
    raise RuntimeError("无效的客户端编号。")


def init_db(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tested_at INTEGER NOT NULL,
            tested_at_iso TEXT NOT NULL,
            static_ip TEXT NOT NULL,
            test_url TEXT NOT NULL,
            is_peak INTEGER NOT NULL,
            candidate_count INTEGER NOT NULL,
            batch_median_ms REAL
        );

        CREATE TABLE IF NOT EXISTS samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL REFERENCES runs(id),
            static_ip TEXT NOT NULL,
            airport TEXT NOT NULL,
            node_name TEXT NOT NULL,
            ok_count INTEGER NOT NULL,
            total_count INTEGER NOT NULL,
            avg_ms REAL,
            min_ms REAL,
            max_ms REAL,
            jitter_ms REAL,
            eff_score REAL NOT NULL,
            phase INTEGER NOT NULL,
            rel_score REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_runs_ip_time ON runs(static_ip, tested_at);
        CREATE INDEX IF NOT EXISTS idx_samples_ip_node ON samples(static_ip, node_name);
        CREATE INDEX IF NOT EXISTS idx_samples_node ON samples(node_name);
        CREATE INDEX IF NOT EXISTS idx_samples_airport ON samples(airport);
        CREATE INDEX IF NOT EXISTS idx_samples_run ON samples(run_id);
    """)
    conn.commit()


def is_peak_hour(dt):
    hm = dt.hour * 60 + dt.minute
    return (19 * 60 + 30) <= hm <= (23 * 60 + 30)


def is_non_airport_token(token):
    t = token.strip()
    if not t or len(t) > 24:
        return True
    upper = t.upper()
    if upper in NON_AIRPORT_TOKENS or t in NON_AIRPORT_TOKENS:
        return True
    if re.fullmatch(r"[\d.]+[xX倍]?", t):
        return True
    if FLAG_RE.search(t):
        return True
    return False


def build_airport_map(node_names, forced_airport=None):
    """推断每个节点的规范机场名：优先级为 --airport/客户端默认机场 > 已知机场/别名表 > 括号/国旗前/分隔符前缀。"""
    if forced_airport:
        canon = canonicalize_airport(forced_airport)
        return {n: canon for n in node_names}

    known_pool = set()
    for k in KNOWN_AIRPORTS:
        if k and str(k).strip():
            known_pool.add(str(k).strip())
    for k, v in AIRPORT_ALIASES.items():
        if k and str(k).strip():
            known_pool.add(str(k).strip())
        if v and str(v).strip():
            known_pool.add(str(v).strip())
    known_sorted = sorted(known_pool, key=len, reverse=True)

    raw_result = {}
    space_candidates = {}
    token_flags = {}
    token_counts = {}

    for name in node_names:
        flag_match = FLAG_RE.search(name)
        node_flag = flag_match.group(0) if flag_match else ""
        stripped = LEADING_FLAGS_RE.sub("", name).strip()

        matched_known = None
        for known in known_sorted:
            esc = re.escape(known)
            if (
                re.match(rf"^[\[\【「(]\s*{esc}\s*[\]\】」)]", name)
                or re.match(rf"^[\[\【「(]\s*{esc}\s*[\]\】」)]", stripped)
                or name.startswith(known)
                or stripped.startswith(known)
            ):
                matched_known = known
                break
        if matched_known:
            raw_result[name] = matched_known
            continue

        m_bracket = (
            re.match(r"^[\[\【「(]([^\]\】」)]{1,24})[\]\】」)]", name.strip())
            or re.match(r"^[\[\【「(]([^\]\】」)]{1,24})[\]\】」)]", stripped)
        )
        if m_bracket:
            cand = m_bracket.group(1).strip()
            if not is_non_airport_token(cand):
                raw_result[name] = cand
                continue

        if flag_match and flag_match.start() > 0:
            before_flag = name[:flag_match.start()].strip()
            before_clean = re.sub(r"^[\[\【「(\s]+|[\]\】」)\s|\-_:：/·]+$", "", before_flag).strip()
            if before_clean and not is_non_airport_token(before_clean):
                raw_result[name] = before_clean
                continue

        m_delim = re.match(r"^([^|｜:：/]{1,20}?)\s*[|｜:：/]\s*\S", stripped)
        if m_delim:
            cand = m_delim.group(1).strip()
            if not is_non_airport_token(cand):
                raw_result[name] = cand
                continue

        m_weak = re.match(r"^([^\s\-_]{1,20})(?:\s+|\s*[-_]\s*)\S", stripped)
        if m_weak:
            cand = m_weak.group(1).strip()
            if not is_non_airport_token(cand):
                space_candidates[name] = (cand, node_flag)
                token_counts[cand] = token_counts.get(cand, 0) + 1
                token_flags.setdefault(cand, set()).add(node_flag)
                continue

        raw_result[name] = DEFAULT_AIRPORT

    for name, (cand, _) in space_candidates.items():
        distinct_flags = {f for f in token_flags.get(cand, set()) if f}
        if len(distinct_flags) >= 2 or token_counts.get(cand, 0) >= 3:
            raw_result[name] = cand
        else:
            raw_result[name] = DEFAULT_AIRPORT

    return {n: canonicalize_airport(ap) for n, ap in raw_result.items()}


def match_probe_target(probes, target):
    """按显示名、存储键或子串唯一匹配目标静态 IP 探针。"""
    t = target.strip()
    exact = [p for p in probes if p["name"] == t or p["static_ip"] == t]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise RuntimeError(f"目标「{t}」命中多个探针，请使用更精确的名称或 IP:端口。")

    fuzzy = [p for p in probes if t.lower() in p["name"].lower() or t.lower() in p["static_ip"].lower()]
    if len(fuzzy) == 1:
        return fuzzy[0]
    if len(fuzzy) > 1:
        opts = ", ".join(f"{p['name']} ({p['static_ip']})" for p in fuzzy)
        raise RuntimeError(f"目标「{t}」匹配不唯一：{opts}")
    opts = ", ".join(f"{p['name']} ({p['static_ip']})" for p in probes)
    raise RuntimeError(f"未找到目标「{t}」。当前可用静态 IP：{opts}")


def choose_probes_for_benchmark(probes, target_arg, run_all):
    """解析本次要测速的静态 IP 列表：多探针且未指定目标时在交互终端提供菜单。"""
    if run_all:
        return probes
    if target_arg:
        return [match_probe_target(probes, target_arg)]
    if len(probes) == 1:
        return probes

    print("检测到多个静态 IP 探针：")
    for idx, p in enumerate(probes, 1):
        mode_tag = "独立前置/支持并行" if p.get("isolated") else "共享前置/串行"
        print(f"  {idx}. {p['name']} ({p['static_ip']}) [{mode_tag}]")
    print("  回车 / a. 全部测速")
    print("  0 / q / Ctrl+C. 取消")

    if not sys.stdin.isatty():
        print("\n非交互环境请通过 --target <名称或IP> 指定单个目标，或传 --all 全测。")
        sys.exit(1)

    try:
        ans = input("\n请选择要测速的编号（直接回车全测，0/q 或 Ctrl+C 取消）: ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
        sys.exit(0)

    if not ans or ans in ("a", "all"):
        return probes
    if ans in ("0", "q", "quit", "exit"):
        print("已取消。")
        sys.exit(0)
    if ans.isdigit() and 1 <= int(ans) <= len(probes):
        return [probes[int(ans) - 1]]
    print("无效选择。")
    sys.exit(1)


def prescreen_one_frontend_node(client, node_name):
    """直测单个机场前置节点自身连通性（完全不经过静态 IP）。"""
    node_enc = urllib.parse.quote(node_name, safe="")
    params = urllib.parse.urlencode({
        "url": TEST_URL,
        "timeout": PRESCREEN_TIMEOUT_MS,
        "expected": EXPECTED_STATUS,
    })
    try:
        _, result = api_request(
            client,
            "GET",
            f"/proxies/{node_enc}/delay?{params}",
            timeout=(PRESCREEN_TIMEOUT_MS / 1000.0) + 2.5,
        )
        delay = result.get("delay") if isinstance(result, dict) else None
        return (float(delay) if isinstance(delay, (int, float)) and delay > 0 else None), False
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise
        return None, False
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, True


def run_phase0_prescreen(client, candidates):
    """
    阶段 0 并发粗筛：不触碰任何静态 IP，并发剔除已宕机机场前置节点，消除链式测速的 5s 级无效超时等待。
    返回 (alive_delays_dict, dead_nodes_list, melted_down_bool)。
    """
    t0 = time.monotonic()
    workers = max(1, min(PRESCREEN_WORKERS, len(candidates)))
    log_print(f"\n=== 阶段 0：机场前置节点并发粗筛（{len(candidates)} 节点，并发={workers}，零静态 IP 触碰）===")

    alive_delays = {}
    dead_nodes = []
    conn_errors = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(prescreen_one_frontend_node, client, node): node
            for node in candidates
        }
        for fut in concurrent.futures.as_completed(future_map):
            node = future_map[fut]
            delay, conn_err = fut.result()
            if delay is not None:
                alive_delays[node] = delay
            else:
                dead_nodes.append(node)
                if conn_err:
                    conn_errors += 1

    elapsed = time.monotonic() - t0
    if not alive_delays:
        reason = "控制端连接异常" if conn_errors >= MAX_CONSECUTIVE_CONN_ERRORS else "全部前置节点直连超时，疑似本地断网"
        log_print(f"[熔断保护] 阶段 0 存活前置节点为 0（{reason}，耗时 {elapsed:.1f}s），已中止本轮测速且不写入数据库。")
        return {}, dead_nodes, True

    log_print(
        f"阶段 0 完成（耗时 {elapsed:.1f}s）：存活 {len(alive_delays)} 个，"
        f"提前淘汰死节点 {len(dead_nodes)} 个（不再撞击静态 IP）。"
    )
    return alive_delays, dead_nodes, False


def test_one_node(client, probe_group_name, probe_proxy_name, node_name):
    """
    将指定隐藏前置组切换至目标机场节点，再探测「机场节点 -> 静态 IP -> TEST_URL」端到端延迟。
    返回 (delay_ms_or_none, is_controller_conn_error)：
      - PUT 阶段 400/404 视为订阅刷新导致节点失效，跳过不崩；
      - PUT 阶段网络不可达视为控制端断连，上报给外层触发连续断连熔断。
    """
    group_enc = urllib.parse.quote(probe_group_name, safe="")
    probe_enc = urllib.parse.quote(probe_proxy_name, safe="")

    try:
        api_request(client, "PUT", f"/proxies/{group_enc}", {"name": node_name}, timeout=5)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise
        return None, False
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, True

    time.sleep(SWITCH_SETTLE_SEC)

    params = urllib.parse.urlencode({
        "url": TEST_URL,
        "timeout": TIMEOUT_MS,
        "expected": EXPECTED_STATUS,
    })
    try:
        _, result = api_request(
            client,
            "GET",
            f"/proxies/{probe_enc}/delay?{params}",
            timeout=(TIMEOUT_MS / 1000.0) + 3.0,
        )
        delay = result.get("delay") if isinstance(result, dict) else None
        return (float(delay) if isinstance(delay, (int, float)) and delay > 0 else None), False
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise
        return None, False
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, False


def calc_single_run_eff_score(ok_delays, total_count, phase):
    """单次综合等效延迟分 = 均延 + 0.5*抖动 + 丢包率*惩罚分（全超时返回固定高惩罚分）。"""
    ok_count = len(ok_delays)
    if ok_count == 0:
        return None, None, None, None, ALL_FAIL_SCORE_MS
    avg_ms = sum(ok_delays) / ok_count
    min_ms = min(ok_delays)
    max_ms = max(ok_delays)
    jitter_ms = (max_ms - min_ms) if ok_count > 1 else (PHASE1_JITTER_FLOOR_MS if phase == 1 else 0.0)
    fail_rate = (total_count - ok_count) / float(total_count)
    eff_score = avg_ms + 0.5 * jitter_ms + fail_rate * FAIL_PENALTY_MS
    return avg_ms, min_ms, max_ms, jitter_ms, eff_score


def compute_relative_scores(records, virtual_baseline=None):
    """
    计算同批次相对分（0-100，60% 排名分 + 40% 相对中位速度优势），消除不同静态 IP 的物理基准延迟差异。
    virtual_baseline 为分层采样中未实测的存活节点近期历史分，仅作中位数与百分位参照（不写入数据库），
    确保局部采样时核心层节点的跨 IP 通用分仍与全量测速保持数学无偏。
    """
    baseline = virtual_baseline or []
    combined = [
        {"is_real": True, "idx": i, "ok": r["ok_count"] > 0, "eff": r["eff_score"]}
        for i, r in enumerate(records)
    ]
    for v in baseline:
        combined.append({
            "is_real": False,
            "idx": -1,
            "ok": bool(v["ok"]),
            "eff": float(v["eff_score"]),
        })

    valid_scores = [item["eff"] for item in combined if item["ok"]]
    batch_median = statistics.median(valid_scores) if valid_scores else None

    sorted_combined = sorted(
        combined,
        key=lambda item: (0 if item["ok"] else 1, item["eff"]),
    )
    total_n = max(len(sorted_combined), 1)

    for rank, item in enumerate(sorted_combined):
        if not item["is_real"]:
            continue
        rec = records[item["idx"]]
        if rec["ok_count"] == 0 or batch_median is None:
            rec["rel_score"] = 0.0
            continue
        rank_pct = ((total_n - rank) / float(total_n)) * 100.0
        speed_adv = 50.0 + ((batch_median - rec["eff_score"]) / max(batch_median, 1.0)) * 100.0
        speed_adv = max(0.0, min(100.0, speed_adv))
        avail_ratio = rec["ok_count"] / float(rec["total_count"])
        rec["rel_score"] = round((0.6 * rank_pct + 0.4 * speed_adv) * avail_ratio, 2)

    return batch_median


def save_run_to_db(conn, now_ts, now_iso, static_ip, is_peak, records, batch_median):
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO runs (tested_at, tested_at_iso, static_ip, test_url, is_peak, candidate_count, batch_median_ms)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (now_ts, now_iso, static_ip, TEST_URL, 1 if is_peak else 0, len(records), batch_median),
    )
    run_id = cur.lastrowid

    rows = [
        (
            run_id,
            static_ip,
            r["airport"],
            r["node_name"],
            r["ok_count"],
            r["total_count"],
            r["avg_ms"],
            r["min_ms"],
            r["max_ms"],
            r["jitter_ms"],
            r["eff_score"],
            r["phase"],
            r["rel_score"],
        )
        for r in records
    ]
    cur.executemany(
        """
        INSERT INTO samples (
            run_id, static_ip, airport, node_name, ok_count, total_count,
            avg_ms, min_ms, max_ms, jitter_ms, eff_score, phase, rel_score
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return run_id


def get_ip_run_count(conn, static_ip):
    row = conn.execute("SELECT COUNT(*) FROM runs WHERE static_ip = ?", (static_ip,)).fetchone()
    return int(row[0]) if row else 0


def get_last_tested_iso(conn, static_ip):
    row = conn.execute(
        "SELECT tested_at_iso FROM runs WHERE static_ip = ? ORDER BY tested_at DESC LIMIT 1",
        (static_ip,),
    ).fetchone()
    return row[0] if row else None


def query_ip_history_ranking(conn, static_ip, live_key_to_node, now_ts):
    """按归一化主键计算单静态 IP 历史榜（指数时间衰减 + 晚高峰加权 + 贝叶斯平滑）。"""
    rows = conn.execute(
        """
        SELECT s.node_name, s.airport, s.ok_count, s.total_count, s.avg_ms, s.jitter_ms,
               s.eff_score, r.tested_at, r.is_peak
        FROM samples s
        JOIN runs r ON s.run_id = r.id
        WHERE s.static_ip = ?
        ORDER BY r.tested_at ASC
        """,
        (static_ip,),
    ).fetchall()

    grouped = {}
    for node_name, raw_airport, ok_c, tot_c, avg_ms, jitter_ms, eff_score, tested_at, is_peak in rows:
        canon_ap = canonicalize_airport(raw_airport)
        node_key = make_node_key(node_name, raw_airport, canon_ap)
        if live_key_to_node is not None and node_key not in live_key_to_node:
            continue

        display_name = live_key_to_node[node_key] if live_key_to_node is not None else node_name
        age_days = max(0.0, (now_ts - tested_at) / 86400.0)
        decay = 0.5 ** (age_days / HALF_LIFE_IP_DAYS)
        w = decay * (PEAK_WEIGHT if is_peak else NORMAL_WEIGHT)

        entry = grouped.setdefault(node_key, {
            "node_key": node_key,
            "node_name": display_name,
            "airport": canon_ap,
            "sum_w": 0.0,
            "sum_w_eff": 0.0,
            "sum_w_avail": 0.0,
            "sum_w_avg": 0.0,
            "sum_w_ok": 0.0,
            "runs": 0,
            "last_avg": None,
            "last_eff": eff_score,
            "last_tested_at": 0,
        })
        entry["node_name"] = display_name
        entry["airport"] = canon_ap
        entry["sum_w"] += w
        entry["sum_w_eff"] += w * eff_score
        entry["sum_w_avail"] += w * (ok_c / float(tot_c))
        if avg_ms is not None:
            entry["sum_w_avg"] += w * avg_ms
            entry["sum_w_ok"] += w
        entry["runs"] += 1
        entry["last_avg"] = avg_ms
        entry["last_eff"] = eff_score
        if tested_at > entry["last_tested_at"]:
            entry["last_tested_at"] = tested_at

    if not grouped:
        return []

    raw_effs = [e["sum_w_eff"] / e["sum_w"] for e in grouped.values() if e["sum_w"] > 0]
    global_prior = statistics.median(raw_effs) if raw_effs else 400.0

    ranking = []
    for e in grouped.values():
        w = e["sum_w"]
        w_eff = e["sum_w_eff"] / w
        w_avail = e["sum_w_avail"] / w
        w_avg = (e["sum_w_avg"] / e["sum_w_ok"]) if e["sum_w_ok"] > 0 else None
        bayes_score = (w * w_eff + BAYES_PRIOR_M * global_prior) / (w + BAYES_PRIOR_M)
        ranking.append({
            "node_key": e["node_key"],
            "node_name": e["node_name"],
            "airport": e["airport"],
            "history_score": bayes_score,
            "weighted_eff": w_eff,
            "weighted_avg": w_avg,
            "avail": w_avail,
            "runs": e["runs"],
            "is_new": e["runs"] <= 2,
            "last_avg": e["last_avg"],
            "last_tested_at": e["last_tested_at"],
        })

    ranking.sort(key=lambda x: (0 if x["avail"] >= MIN_HISTORY_AVAIL else (1 if x["avail"] > 0 else 2), x["history_score"], -x["avail"]))
    return ranking


def query_global_history_ranking(conn, live_key_to_node, now_ts):
    """按归一化主键计算跨静态 IP 的整体最优节点榜与各机场综合表现榜。"""
    rows = conn.execute(
        """
        SELECT s.node_name, s.airport, s.ok_count, s.total_count, s.rel_score,
               s.static_ip, r.tested_at, r.is_peak
        FROM samples s
        JOIN runs r ON s.run_id = r.id
        ORDER BY r.tested_at ASC
        """
    ).fetchall()

    grouped = {}
    for node_name, raw_airport, ok_c, tot_c, rel_score, static_ip, tested_at, is_peak in rows:
        canon_ap = canonicalize_airport(raw_airport)
        node_key = make_node_key(node_name, raw_airport, canon_ap)
        if live_key_to_node is not None and node_key not in live_key_to_node:
            continue

        display_name = live_key_to_node[node_key] if live_key_to_node is not None else node_name
        age_days = max(0.0, (now_ts - tested_at) / 86400.0)
        decay = 0.5 ** (age_days / HALF_LIFE_GLOBAL_DAYS)
        w = decay * (PEAK_WEIGHT if is_peak else NORMAL_WEIGHT)

        entry = grouped.setdefault(node_key, {
            "node_key": node_key,
            "node_name": display_name,
            "airport": canon_ap,
            "sum_w": 0.0,
            "sum_w_rel": 0.0,
            "sum_w_avail": 0.0,
            "runs": 0,
            "ips": set(),
        })
        entry["node_name"] = display_name
        entry["airport"] = canon_ap
        entry["sum_w"] += w
        entry["sum_w_rel"] += w * rel_score
        entry["sum_w_avail"] += w * (ok_c / float(tot_c))
        entry["runs"] += 1
        entry["ips"].add(static_ip)

    node_ranking = []
    airport_buckets = {}

    for e in grouped.values():
        w = e["sum_w"]
        w_rel = e["sum_w_rel"] / w
        w_avail = e["sum_w_avail"] / w
        global_score = (w * w_rel + BAYES_PRIOR_M * 50.0) / (w + BAYES_PRIOR_M)
        item = {
            "node_key": e["node_key"],
            "node_name": e["node_name"],
            "airport": e["airport"],
            "global_score": global_score,
            "avail": w_avail,
            "runs": e["runs"],
            "ip_count": len(e["ips"]),
        }
        node_ranking.append(item)
        airport_buckets.setdefault(item["airport"], []).append(item)

    node_ranking.sort(key=lambda x: (-x["global_score"], -x["avail"]))

    airport_summary = []
    for airport, items in airport_buckets.items():
        items_sorted = sorted(items, key=lambda x: -x["global_score"])
        top_slice = items_sorted[:min(5, len(items_sorted))]
        top_avg = sum(i["global_score"] for i in top_slice) / len(top_slice)
        overall_avail = sum(i["avail"] for i in items) / len(items)
        airport_summary.append({
            "airport": airport,
            "node_count": len(items),
            "top5_score": top_avg,
            "avg_avail": overall_avail,
            "best_node": items_sorted[0]["node_name"],
        })

    airport_summary.sort(key=lambda x: (-x["top5_score"], -x["avg_avail"]))
    return node_ranking, airport_summary


def plan_stratified_candidates(
    alive_nodes,
    dead_prescreen_nodes,
    alive_delays,
    airport_map,
    ip_ranking,
    ip_run_count,
    now_ts,
    force_full=False,
):
    """
    基于当前静态 IP 的历史置信度构造三层采样计划（在主线程完成，工作线程零 SQLite 接触）：
      - 核心/探索层（每轮必测）：新节点(<3次)、历史 Top 30、达标边界附近、每机场前 3 个存活节点
      - 观察层（隔轮抽测）：中段节点，距上次实测 >= 10 小时按最久未测优先抽测
      - 冷宫层（周期复苏）：长期低可用/高延迟节点，距上次实测 >= 48 小时按最久未测优先抽测
    被跳过的节点不写入假样本，仅将其近期历史分作为虚拟基线参与相对分计算。
    """
    use_stratified = (
        (not force_full)
        and ENABLE_STRATIFIED_SAMPLING
        and ip_run_count >= STRATIFIED_MIN_RUNS
        and len(alive_nodes) > STRATIFIED_MIN_ALIVE_NODES
    )

    if not use_stratified:
        ordered = sorted(alive_nodes, key=lambda n: alive_delays.get(n, 99999.0))
        return {
            "stratified": False,
            "test_nodes": ordered,
            "dead_prescreen_nodes": list(dead_prescreen_nodes),
            "virtual_baseline": [],
            "counts": {
                "core": len(ordered),
                "obs": 0,
                "cold": 0,
                "skipped": 0,
                "dead_p0": len(dead_prescreen_nodes),
            },
        }

    rank_by_key = {item["node_key"]: (idx, item) for idx, item in enumerate(ip_ranking)}

    avail_ok = [r for r in ip_ranking if r["avail"] >= MIN_HISTORY_AVAIL]
    boundary_limit = None
    if avail_ok:
        best_score = min(r["history_score"] for r in avail_ok)
        qual_thr = min(
            QUALIFY_MAX_SCORE_MS,
            max(best_score * QUALIFY_SCORE_RATIO, best_score + QUALIFY_SCORE_ADD_MS),
        )
        boundary_limit = qual_thr * STRATIFIED_BOUNDARY_RATIO

    # 为每家机场保底锁定前 STRATIFIED_PER_AIRPORT_MIN 个存活节点，防小机场被挤压
    per_airport_protected = set()
    alive_by_ap = {}
    for n in alive_nodes:
        ap = airport_map[n]
        nk = make_node_key(n, ap, ap)
        hist_item = rank_by_key[nk][1] if nk in rank_by_key else None
        sort_key = (
            hist_item["history_score"] if hist_item else alive_delays.get(n, 99999.0),
            alive_delays.get(n, 99999.0),
        )
        alive_by_ap.setdefault(ap, []).append((sort_key, nk))
    for items in alive_by_ap.values():
        items.sort(key=lambda x: x[0])
        for _, nk in items[:STRATIFIED_PER_AIRPORT_MIN]:
            per_airport_protected.add(nk)

    core_nodes = []
    obs_candidates = []    # (last_tested_at, node, hist_item)
    cold_candidates = []   # (last_tested_at, node, hist_item)
    skipped_items = []     # hist_item

    for node in alive_nodes:
        ap = airport_map[node]
        nk = make_node_key(node, ap, ap)
        ranked = rank_by_key.get(nk)

        if ranked is None:
            core_nodes.append(node)
            continue

        rank_idx, item = ranked
        in_core = (
            item["runs"] < STRATIFIED_NEW_NODE_RUNS
            or rank_idx < STRATIFIED_CORE_TOP_N
            or nk in per_airport_protected
            or (
                boundary_limit is not None
                and item["avail"] >= MIN_HISTORY_AVAIL * 0.85
                and item["history_score"] <= boundary_limit
            )
        )
        if in_core:
            core_nodes.append(node)
            continue

        age_hours = max(0.0, (now_ts - item["last_tested_at"]) / 3600.0)
        is_obs = (
            item["avail"] >= STRATIFIED_OBS_MIN_AVAIL
            and item["history_score"] <= QUALIFY_MAX_SCORE_MS * 1.25
        )
        if is_obs:
            if age_hours >= STRATIFIED_OBS_INTERVAL_HOURS:
                obs_candidates.append((item["last_tested_at"], node, item))
            else:
                skipped_items.append(item)
        else:
            if age_hours >= STRATIFIED_COLD_INTERVAL_HOURS:
                cold_candidates.append((item["last_tested_at"], node, item))
            else:
                skipped_items.append(item)

    obs_candidates.sort(key=lambda x: x[0])
    cold_candidates.sort(key=lambda x: x[0])

    obs_picked = obs_candidates[:STRATIFIED_OBS_MAX_PER_RUN]
    cold_picked = cold_candidates[:STRATIFIED_COLD_MAX_PER_RUN]
    for _, _, item in obs_candidates[STRATIFIED_OBS_MAX_PER_RUN:]:
        skipped_items.append(item)
    for _, _, item in cold_candidates[STRATIFIED_COLD_MAX_PER_RUN:]:
        skipped_items.append(item)

    core_nodes.sort(key=lambda n: alive_delays.get(n, 99999.0))
    obs_nodes = [n for _, n, _ in obs_picked]
    cold_nodes = [n for _, n, _ in cold_picked]
    test_nodes = core_nodes + obs_nodes + cold_nodes

    # 极端兜底：确保待测集永不为空
    if not test_nodes and alive_nodes:
        test_nodes = sorted(alive_nodes, key=lambda n: alive_delays.get(n, 99999.0))
        skipped_items = []

    virtual_baseline = [
        {"ok": item["avail"] > 0, "eff_score": item["weighted_eff"]}
        for item in skipped_items
    ]

    return {
        "stratified": True,
        "test_nodes": test_nodes,
        "dead_prescreen_nodes": list(dead_prescreen_nodes),
        "virtual_baseline": virtual_baseline,
        "counts": {
            "core": len(core_nodes),
            "obs": len(obs_nodes),
            "cold": len(cold_nodes),
            "skipped": len(skipped_items),
            "dead_p0": len(dead_prescreen_nodes),
        },
    }


def select_recommended_nodes(ip_ranking):
    """达标全量筛选（不设输出总上限）+ 无达标机场最优兜底 + 前 15 展示位多机场均衡排序。"""
    alive = [r for r in ip_ranking if r["avail"] > 0]
    if not alive:
        return [], {
            "best_score": None,
            "threshold": None,
            "qualified_count": 0,
            "fallback_count": 0,
            "soft_cap": 0,
        }

    avail_ok = [r for r in alive if r["avail"] >= MIN_HISTORY_AVAIL]
    if avail_ok:
        best_score = min(r["history_score"] for r in avail_ok)
        threshold = min(
            QUALIFY_MAX_SCORE_MS,
            max(best_score * QUALIFY_SCORE_RATIO, best_score + QUALIFY_SCORE_ADD_MS),
        )
        qualified = [
            {**r, "pick_status": "qualified"}
            for r in avail_ok
            if r["history_score"] <= threshold
        ]
    else:
        best_score = None
        threshold = None
        qualified = []

    qualified_airports = {r["airport"] for r in qualified}

    alive_by_airport = {}
    for r in alive:
        alive_by_airport.setdefault(r["airport"], []).append(r)

    fallbacks = []
    for ap, items in alive_by_airport.items():
        if ap in qualified_airports:
            continue
        items_sorted = sorted(
            items,
            key=lambda x: (0 if x["avail"] >= MIN_HISTORY_AVAIL else 1, x["history_score"], -x["avail"]),
        )
        fallbacks.append({**items_sorted[0], "pick_status": "fallback"})

    fallbacks.sort(
        key=lambda x: (0 if x["avail"] >= MIN_HISTORY_AVAIL else 1, x["history_score"], -x["avail"])
    )

    if len(qualified_airports) <= 1:
        soft_cap = DISPLAY_TOP_LIMIT
    elif len(qualified_airports) == 2:
        soft_cap = max(8, math.ceil(DISPLAY_TOP_LIMIT / 2.0))
    else:
        soft_cap = DISPLAY_SOFT_CAP_PER_AIRPORT

    front_picked = []
    front_keys = set()
    ap_counts = {}

    for item in qualified:
        if len(front_picked) >= DISPLAY_TOP_LIMIT:
            break
        ap = item["airport"]
        if ap_counts.get(ap, 0) >= soft_cap:
            continue
        front_picked.append(item)
        front_keys.add(item["node_key"])
        ap_counts[ap] = ap_counts.get(ap, 0) + 1

    remaining_qualified = [item for item in qualified if item["node_key"] not in front_keys]
    ordered = front_picked + remaining_qualified + fallbacks

    meta = {
        "best_score": best_score,
        "threshold": threshold,
        "qualified_count": len(qualified),
        "fallback_count": len(fallbacks),
        "soft_cap": soft_cap,
    }
    return ordered, meta


def handle_list_targets(conn, workspace, args):
    print("已配置客户端连接状态：")
    for cfg in CLIENTS:
        client = dict(cfg)
        if args.secret is not None:
            client["secret"] = args.secret
        ok, probes, all_nodes, sub_name, err = probe_client(client, timeout=1.5)
        prof_tag = f"隔离库: {client['profile']}" if client.get("profile") else "主聚合库"
        if ok:
            sub_tag = f" | 订阅: {sub_name}" if sub_name else " | 订阅: (未透传)"
            print(f"  - {client['name']} ({client['controller']}) | 在线 | {prof_tag}{sub_tag} | 探针 {len(probes)} 个 / 节点 {len(all_nodes)} 个")
            for idx, p in enumerate(probes, 1):
                last_iso = get_last_tested_iso(conn, p["static_ip"]) or "当前工作区无记录"
                iso_tag = "独立前置" if p.get("isolated") else "共享前置(旧版Scripts)"
                print(f"      {idx}. {p['name']} | 存储键: {p['static_ip']} | {iso_tag} | 最近测速: {last_iso}")
        else:
            print(f"  - {client['name']} ({client['controller']}) | 离线/不可用 | {prof_tag} | {err}")

    rows = conn.execute(
        """
        SELECT static_ip, COUNT(*) AS run_cnt, MAX(tested_at_iso) AS last_time
        FROM runs
        GROUP BY static_ip
        ORDER BY MAX(tested_at) DESC
        """
    ).fetchall()
    print(f"\n当前工作区（{workspace['label']} -> {workspace['db']}）已记录静态 IP：")
    if not rows:
        print("  暂无记录。")
    else:
        for ip, run_cnt, last_time in rows:
            print(f"  - {ip} | 测速 {run_cnt} 次 | 最近: {last_time}")

    profiles = list_existing_profiles()
    if profiles:
        print("\n已存在的隔离工作区（可用 --profile <名称> 查询或导出）：")
        for p in profiles:
            print(f"  - {p}")


def handle_list_airports(conn, workspace):
    rows = conn.execute(
        """
        SELECT airport, COUNT(*) AS sample_cnt, COUNT(DISTINCT node_name) AS node_cnt, MAX(node_name)
        FROM samples
        GROUP BY airport
        ORDER BY sample_cnt DESC
        """
    ).fetchall()
    print(f"工作区：{workspace['label']} ({workspace['db']})")
    if not rows:
        print("历史数据库暂无任何记录。")
        return
    print("数据库内已记录机场清单：")
    for ap, sample_cnt, node_cnt, example_node in rows:
        canon = canonicalize_airport(ap)
        alias_note = f" -> 映射为 [{canon}]" if canon != ap else ""
        print(f"  - {ap}{alias_note} | 样本 {sample_cnt} 条 | 节点 {node_cnt} 个 | 示例: {example_node}")


def handle_merge_airport(conn, old_ap, new_ap, replace_pair=None, keep_node_name=False, auto_yes=False):
    """合并历史库中的旧机场名，并可选同步替换 node_name 中的旧前缀片段。"""
    old_ap = old_ap.strip()
    new_ap = new_ap.strip()
    rows = conn.execute(
        "SELECT id, node_name FROM samples WHERE airport = ?",
        (old_ap,),
    ).fetchall()
    if not rows:
        print(f"未在数据库中找到机场名为「{old_ap}」的历史记录。")
        return

    old_sub, new_sub = (replace_pair[0], replace_pair[1]) if replace_pair else (old_ap, new_ap)
    do_replace = (not keep_node_name) and (old_sub != "") and (old_sub != new_sub)

    preview_map = {}
    for _, node_name in rows:
        if node_name in preview_map:
            continue
        new_node_name = node_name.replace(old_sub, new_sub, 1) if do_replace else node_name
        preview_map[node_name] = new_node_name
        if len(preview_map) >= 8:
            break

    print(f"即将合并历史记录：{len(rows)} 条样本")
    print(f"  机场名：{old_ap}  -->  {new_ap}")
    if do_replace:
        print(f"  节点名局部替换（首次命中）：{old_sub!r}  -->  {new_sub!r}")
    else:
        print("  节点名：保持不变")
    print("  变更示例：")
    for before, after in preview_map.items():
        mark = "（不变）" if before == after else f" --> {after}"
        print(f"    {before}{mark}")

    if not auto_yes:
        ans = input("\n确认写入数据库？[y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("已取消，未修改数据库。")
            return

    cur = conn.cursor()
    if do_replace:
        updates = [
            (new_ap, node_name.replace(old_sub, new_sub, 1), row_id)
            for row_id, node_name in rows
        ]
        cur.executemany("UPDATE samples SET airport = ?, node_name = ? WHERE id = ?", updates)
    else:
        cur.execute("UPDATE samples SET airport = ? WHERE airport = ?", (new_ap, old_ap))
    conn.commit()
    print(f"合并完成，已更新 {len(rows)} 条历史样本。")


def format_node_comment(item):
    avg_str = f"{item['weighted_avg']:.0f}ms" if item["weighted_avg"] is not None else "N/A"
    tags = []
    if item.get("pick_status") == "fallback":
        tags.append("兜底")
    if item.get("is_new"):
        tags.append("新")
    tag_str = f"[{'/'.join(tags)}] " if tags else ""
    return (
        f"{tag_str}{item['airport']} | 历史分 {item['history_score']:.1f} "
        f"| 均延 {avg_str} | 可用 {item['avail']*100:.0f}% ({item['runs']}次)"
    )


def export_recommendations(export_entries, now_iso, workspace):
    """同步导出 Merge.yaml 片段（YAML）与 Worker/FlClash 私密配置片段（严格合法 JSON）。"""
    valid_entries = [e for e in export_entries if e["picked"]]
    if not valid_entries:
        return

    yaml_lines = [
        f"# 导出时间: {now_iso}",
        f"# 工作区: {workspace['label']}",
        f"# 说明: 按静态 IP 分段导出全部达标节点及单机场兜底节点（客户端每组自动截取命中的前 {DISPLAY_TOP_LIMIT} 个显示）。",
        "# 用法: 将对应静态 IP 下的 nodes: 块复制到 Merge.yaml 对应条目中即可。",
        "",
    ]
    for entry in valid_entries:
        meta = entry["meta"]
        picked = entry["picked"]
        thr_str = f"<= {meta['threshold']:.1f}ms (可用率 >= {MIN_HISTORY_AVAIL*100:.0f}%)" if meta["threshold"] is not None else "无达标（仅兜底）"
        yaml_lines.append("# " + "=" * 68)
        yaml_lines.append(f"# 静态 IP: {entry['name']} ({entry['static_ip']}) | 最近测速: {entry['last_iso']}")
        yaml_lines.append(
            f"# 达标界限: {thr_str} | 共 {len(picked)} 个（达标 {meta['qualified_count']} + 机场兜底 {meta['fallback_count']}）"
        )
        yaml_lines.append("# " + "=" * 68)
        yaml_lines.append("    nodes:")
        for idx, item in enumerate(picked):
            if idx == DISPLAY_TOP_LIMIT:
                yaml_lines.append(f"      # --- 以下为第 {DISPLAY_TOP_LIMIT + 1}+ 位备选（切回单机场订阅时自动前移补位） ---")
            yaml_lines.append(
                f"      - {json.dumps(item['node_name'], ensure_ascii=False)}"
                f"  # {format_node_comment(item)}"
            )
        yaml_lines.append("")

    with open(workspace["yaml"], "w", encoding="utf-8") as f:
        f.write("\n".join(yaml_lines))

    json_entries = []
    for entry in valid_entries:
        meta = entry["meta"]
        picked = entry["picked"]
        thr_str = (
            f"<= {meta['threshold']:.1f}ms (可用率 >= {MIN_HISTORY_AVAIL*100:.0f}%)"
            if meta["threshold"] is not None
            else "无达标（仅兜底）"
        )
        item_obj = {
            "name": entry["name"],
            "staticIp": entry["static_ip"],
            "lastTestedAt": entry["last_iso"],
            "summary": (
                f"达标界限 {thr_str} | 共 {len(picked)} 个"
                f"（达标 {meta['qualified_count']} + 机场兜底 {meta['fallback_count']}）"
            ),
        }

        by_airport = {}
        for item in picked:
            by_airport.setdefault(item["airport"], []).append(item["node_name"])
        if len(by_airport) > 1 or (len(by_airport) == 1 and DEFAULT_AIRPORT not in by_airport):
            item_obj["nodesByAirport"] = by_airport

        item_obj["nodes"] = [item["node_name"] for item in picked]
        json_entries.append(item_obj)

    json_payload = {
        "exportedAt": now_iso,
        "workspace": workspace["label"],
        "usage": (
            '将对应静态 IP 下的 "nodes" 整段（或仅复制数组 [...]）直接覆盖到 '
            "Cloudflare KV / WorkerPrivateConfig.json 对应条目中；单机场按需选用 nodesByAirport。"
        ),
        "displayTopLimit": DISPLAY_TOP_LIMIT,
        "staticProxies": json_entries,
    }

    with open(workspace["json"], "w", encoding="utf-8") as f:
        json.dump(json_payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def print_single_ip_report(target_name, static_ip, current_records, ip_ranking, picked, meta):
    label = f"{target_name} ({static_ip})" if target_name != static_ip else static_ip

    if current_records:
        ok_records = [r for r in current_records if r["ok_count"] > 0]
        ok_records.sort(key=lambda x: x["eff_score"])
        print("\n" + "=" * 74)
        print(f"一、本次测速最优 Top 10（{label}）")
        print("=" * 74)
        for idx, r in enumerate(ok_records[:10], 1):
            phase_tag = f"{r['ok_count']}/{r['total_count']}"
            jitter_str = f"{r['jitter_ms']:.0f}ms" if r["jitter_ms"] is not None else "-"
            print(
                f"{idx:>2}. 均延 {r['avg_ms']:>5.1f}ms | 抖动 {jitter_str:<5} | 成功 {phase_tag:<3} "
                f"| [{r['airport']}] {r['node_name']}"
            )

    thr_desc = (
        f"历史分 <= {meta['threshold']:.1f}ms 且可用率 >= {MIN_HISTORY_AVAIL*100:.0f}%"
        if meta["threshold"] is not None
        else "无达标节点（启用机场兜底）"
    )
    print("\n" + "=" * 74)
    print(f"二、当前静态 IP 历史最优 Top 15（{label}）")
    print(f"    达标界限：{thr_desc}")
    print("=" * 74)

    picked_status = {item["node_key"]: item["pick_status"] for item in picked}
    if not ip_ranking:
        print("暂无该静态 IP 的历史记录。")
    else:
        for idx, item in enumerate(ip_ranking[:15], 1):
            avg_str = f"{item['weighted_avg']:>5.1f}ms" if item["weighted_avg"] is not None else "  N/A "
            st = picked_status.get(item["node_key"])
            if st == "qualified":
                badge = "[达标]"
            elif st == "fallback":
                badge = "[兜底]"
            else:
                badge = "      "
            new_tag = "*" if item["is_new"] else " "
            print(
                f"{idx:>2}. {badge}{new_tag} 历史分 {item['history_score']:>5.1f} | 衰减均延 {avg_str} "
                f"| 可用 {item['avail']*100:>3.0f}% | {item['runs']:>2}次 | [{item['airport']}] {item['node_name']}"
            )

    if current_records and ip_ranking:
        ok_sorted = sorted([r for r in current_records if r["ok_count"] > 0], key=lambda x: x["eff_score"])
        top20_cut = max(3, math.ceil(len(ok_sorted) * 0.2))
        top20_keys = {r["node_key"] for r in ok_sorted[:top20_cut]}
        new_stars = [item for item in ip_ranking if item["is_new"] and item["node_key"] in top20_keys]
        if new_stars:
            print("\n--- 新节点 / 新机场潜力观察区（历史 <=2 次且本次进入前 20%）---")
            for item in new_stars[:8]:
                last_str = f"{item['last_avg']:.1f}ms" if item["last_avg"] is not None else "N/A"
                print(
                    f"  * [新] 本次 {last_str:<7} | 历史分 {item['history_score']:>5.1f} "
                    f"| {item['runs']}次 | [{item['airport']}] {item['node_name']}"
                )

    print("\n" + "-" * 74)
    if not picked:
        print(f"推荐输出（{label}）：无可用节点（全部历史超时）。")
    else:
        print(
            f"推荐输出（{label}）：共导出 {len(picked)} 个节点"
            f"（达标 {meta['qualified_count']} + 机场兜底 {meta['fallback_count']}，"
            f"客户端面板自动显示命中前 {DISPLAY_TOP_LIMIT} 个）"
        )
        for idx, item in enumerate(picked[:DISPLAY_TOP_LIMIT], 1):
            tag = "[兜底] " if item["pick_status"] == "fallback" else ""
            print(f"  {idx:>2}. {tag}[{item['airport']}] {item['node_name']} ({item['history_score']:.1f})")
        if len(picked) > DISPLAY_TOP_LIMIT:
            print(f"  ... 其余 {len(picked) - DISPLAY_TOP_LIMIT} 个备选节点已完整写入导出文件。")


def print_global_report(global_ranking, airport_summary):
    print("\n" + "=" * 74)
    print("三、跨静态 IP 整体最优 Top 10（相对表现分，满分 100，用于评估通用底座质量）")
    print("=" * 74)
    if not global_ranking:
        print("暂无跨 IP 历史记录。")
    else:
        for idx, item in enumerate(global_ranking[:10], 1):
            print(
                f"{idx:>2}. 综合分 {item['global_score']:>5.1f} | 可用 {item['avail']*100:>3.0f}% "
                f"| 跨 {item['ip_count']} IP / {item['runs']:>2}次 | [{item['airport']}] {item['node_name']}"
            )

    if airport_summary:
        print("\n--- 各机场综合底座表现（按 Top5 节点平均综合分排序）---")
        for idx, ap in enumerate(airport_summary, 1):
            print(
                f"{idx:>2}. {ap['airport']:<12} | Top5 均分 {ap['top5_score']:>5.1f} "
                f"| 整体可用 {ap['avg_avail']*100:>3.0f}% | 存活节点 {ap['node_count']:>3}"
            )


def run_benchmark_for_probe(client, probe, plan, airport_map, log_prefix=""):
    """
    对单个静态 IP 执行两阶段串行测速（严格保持单 IP 并发=1 且间隔 >= SLEEP_BETWEEN_NODES）。
    本函数不直接操作 SQLite，仅返回测速结果载荷供主线程统一落库；异常或全超时自动熔断返回 None。
    """
    t0 = time.monotonic()
    run_dt = datetime.datetime.now()
    run_ts = int(run_dt.timestamp())
    run_iso = run_dt.strftime("%Y-%m-%d %H:%M:%S")
    peak = is_peak_hour(run_dt)

    static_ip = probe["static_ip"]
    probe_group_name = probe["probe_group"]
    probe_proxy_name = probe["proxy_name"]
    test_nodes = plan["test_nodes"]
    dead_prescreen_nodes = plan["dead_prescreen_nodes"]
    counts = plan["counts"]

    all_plan_nodes = test_nodes + dead_prescreen_nodes
    detected_airports = sorted({airport_map[n] for n in all_plan_nodes})

    if plan["stratified"]:
        plan_desc = (
            f"分层采样：实测 {len(test_nodes)} 个"
            f"（核心 {counts['core']} / 观察 {counts['obs']} / 冷宫 {counts['cold']}），"
            f"跳过 {counts['skipped']} 个，阶段 0 淘汰 {counts['dead_p0']} 个"
        )
    else:
        plan_desc = f"全量测速：实测 {len(test_nodes)} 个，阶段 0 淘汰 {counts['dead_p0']} 个"

    log_print(
        f"\n{log_prefix}" + "#" * 66 + "\n"
        f"{log_prefix}开始测速：{probe['name']} ({static_ip}) | 时段：{'晚高峰 (1.4x)' if peak else '常规 (1.0x)'}\n"
        f"{log_prefix}识别到机场 ({len(detected_airports)})：{', '.join(detected_airports)}\n"
        f"{log_prefix}{plan_desc}\n"
        f"{log_prefix}前置选择器：{probe_group_name}（单 IP 严格并发=1，间隔 {SLEEP_BETWEEN_NODES:.2f}s）\n"
        f"{log_prefix}" + "#" * 66
    )
    log_print(f"{log_prefix}=== 第一阶段：并发=1 初筛（{len(test_nodes)} 节点）===")

    phase1_results = {}
    consecutive_conn_errors = 0

    for idx, node in enumerate(test_nodes, 1):
        delay, conn_err = test_one_node(client, probe_group_name, probe_proxy_name, node)
        if conn_err:
            consecutive_conn_errors += 1
            log_print(f"{log_prefix}[{idx:>3}/{len(test_nodes)}] 控制端断连 | [{airport_map[node]}] {node}")
            if consecutive_conn_errors >= MAX_CONSECUTIVE_CONN_ERRORS:
                log_print(
                    f"\n{log_prefix}[熔断保护] 连续 {consecutive_conn_errors} 次无法连接客户端外部控制接口，"
                    "疑似客户端退出或内核重启，已中止本目标测速且不写入数据库。"
                )
                return None
        else:
            consecutive_conn_errors = 0
            status_str = f"{delay:.0f} ms" if delay is not None else "超时/失败"
            log_print(f"{log_prefix}[{idx:>3}/{len(test_nodes)}] {status_str:<10} | [{airport_map[node]}] {node}")

        phase1_results[node] = delay
        time.sleep(SLEEP_BETWEEN_NODES)

    phase1_ok = [(n, d) for n, d in phase1_results.items() if d is not None]
    if not phase1_ok:
        log_print(
            f"\n{log_prefix}[熔断保护] 本轮实测的 {len(test_nodes)} 个候选节点全部超时/失败，"
            "疑似本地断网、客户端异常或该静态 IP 临时维护，已跳过写入历史数据库以防拉低历史评分。"
        )
        return None

    phase1_ok.sort(key=lambda x: x[1])
    shortlist = [n for n, _ in phase1_ok[:TOP_N_VERIFY]]

    phase2_samples = {n: [] for n in shortlist}
    if shortlist and VERIFY_ROUNDS > 0:
        log_print(f"\n{log_prefix}=== 第二阶段：Top {len(shortlist)} 节点 {VERIFY_ROUNDS} 轮交叉复测 ===")
        for r in range(1, VERIFY_ROUNDS + 1):
            log_print(f"{log_prefix}--- 第 {r}/{VERIFY_ROUNDS} 轮 ---")
            for node in shortlist:
                delay, conn_err = test_one_node(client, probe_group_name, probe_proxy_name, node)
                if conn_err:
                    consecutive_conn_errors += 1
                    log_print(f"{log_prefix}  控制端断连 | [{airport_map[node]}] {node}")
                    if consecutive_conn_errors >= MAX_CONSECUTIVE_CONN_ERRORS:
                        log_print(
                            f"\n{log_prefix}[熔断保护] 复测阶段连续 {consecutive_conn_errors} 次无法连接客户端外部控制接口，"
                            "已中止本目标测速且不写入数据库。"
                        )
                        return None
                else:
                    consecutive_conn_errors = 0
                    log_print(f"{log_prefix}  {f'{delay:.0f} ms' if delay is not None else '失败':<8} | [{airport_map[node]}] {node}")

                phase2_samples[node].append(delay)
                time.sleep(SLEEP_BETWEEN_NODES)

    records = []
    for node in test_nodes:
        if node in phase2_samples and VERIFY_ROUNDS > 0:
            raw_list = phase2_samples[node]
            ok_delays = [d for d in raw_list if d is not None]
            total_c = len(raw_list)
            phase = 2
        else:
            d = phase1_results[node]
            ok_delays = [d] if d is not None else []
            total_c = 1
            phase = 1

        avg_ms, min_ms, max_ms, jitter_ms, eff_score = calc_single_run_eff_score(ok_delays, total_c, phase)
        ap = airport_map[node]
        records.append({
            "airport": ap,
            "node_name": node,
            "node_key": make_node_key(node, ap, ap),
            "ok_count": len(ok_delays),
            "total_count": total_c,
            "avg_ms": avg_ms,
            "min_ms": min_ms,
            "max_ms": max_ms,
            "jitter_ms": jitter_ms,
            "eff_score": eff_score,
            "phase": phase,
            "rel_score": 0.0,
        })

    # 阶段 0 已确认宕机的机场节点记为 phase=0 失败样本，保证死节点可用率正常衰减而不触碰静态 IP
    for node in dead_prescreen_nodes:
        ap = airport_map[node]
        records.append({
            "airport": ap,
            "node_name": node,
            "node_key": make_node_key(node, ap, ap),
            "ok_count": 0,
            "total_count": 1,
            "avg_ms": None,
            "min_ms": None,
            "max_ms": None,
            "jitter_ms": None,
            "eff_score": ALL_FAIL_SCORE_MS,
            "phase": 0,
            "rel_score": 0.0,
        })

    if not any(r["ok_count"] > 0 for r in records):
        log_print(
            f"\n{log_prefix}[熔断保护] 复测后全批次有效样本为 0，疑似网络中断，已跳过写入历史数据库。"
        )
        return None

    batch_median = compute_relative_scores(records, virtual_baseline=plan["virtual_baseline"])
    elapsed = time.monotonic() - t0
    log_print(f"{log_prefix}测速完成（耗时 {elapsed:.1f}s，有效节点 {sum(1 for r in records if r['ok_count'] > 0)} 个）")

    return {
        "run_ts": run_ts,
        "run_iso": run_iso,
        "peak": peak,
        "records": records,
        "batch_median": batch_median,
        "elapsed": elapsed,
    }


def acquire_global_lock():
    """获取全局唯一互斥锁，确保整机同一时刻严格只有 1 个测速进程运行。"""
    fp = open(GLOBAL_LOCK_PATH, "a+", encoding="utf-8")
    try:
        fp.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fp
    except OSError:
        fp.close()
        return None


def release_global_lock(fp):
    if fp is None:
        return
    try:
        fp.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        fp.close()


def resolve_initial_profile(args, active_client=None):
    """确定显式工作区名：--force-main > --profile > 客户端绑定 profile > --airport > 主聚合库。"""
    if args.force_main:
        return None
    if args.profile:
        return args.profile
    if active_client and active_client.get("profile"):
        return active_client["profile"]
    if args.airport:
        return args.airport
    return None


def pick_isolated_profile_name(detected_sub_name, detected_airports, active_client):
    """生成隔离工作区目录名：优先真实订阅名 > 唯一识别机场名 > 客户端兜底名。"""
    if detected_sub_name:
        return detected_sub_name
    if len(detected_airports) == 1 and detected_airports[0] != DEFAULT_AIRPORT:
        return detected_airports[0]
    client_name = active_client["name"] if active_client else "client"
    return f"single_{client_name}"


def resolve_workspace_with_guard(args, active_client, detected_sub_name, detected_airports):
    """
    双层隔离校验，返回 (workspace, isolation_reason)：
      第一层：若配置了 MAIN_SUBSCRIPTION_NAMES 且客户端透传了真实订阅名，不在白名单内一律强制隔离；
      第二层：兜底交集校验，防止单机场节点带 [中转]/[家宽] 等标签前缀绕过单机场检测。
    """
    initial_profile = resolve_initial_profile(args, active_client)
    workspace = resolve_workspace_paths(initial_profile)

    if not workspace["is_main"] or args.force_main or args.profile:
        return workspace, None

    # 第一层：客户端透传的真实订阅名白名单校验
    if MAIN_SUBSCRIPTION_NAMES and detected_sub_name:
        allowed = {s.strip().lower() for s in MAIN_SUBSCRIPTION_NAMES if s.strip()}
        if detected_sub_name.strip().lower() in allowed:
            return workspace, None
        iso_ws = resolve_workspace_paths(detected_sub_name)
        return iso_ws, f"当前订阅「{detected_sub_name}」不在 MAIN_SUBSCRIPTION_NAMES 白名单中"

    # 第二层：未配置订阅白名单或客户端未透传订阅名时，使用已知/主库机场交集兜底
    if not AUTO_ISOLATE_SINGLE_AIRPORT:
        return workspace, None

    main_db_airports = get_db_canonical_airports(workspace["db"])
    known_airports = (
        {canonicalize_airport(a) for a in KNOWN_AIRPORTS if str(a or "").strip()}
        | {canonicalize_airport(v) for v in AIRPORT_ALIASES.values() if str(v or "").strip()}
    )
    known_airports.discard(DEFAULT_AIRPORT)
    trusted_airports = main_db_airports | known_airports

    real_detected = {a for a in detected_airports if a != DEFAULT_AIRPORT}
    iso_name = pick_isolated_profile_name(detected_sub_name, detected_airports, active_client)

    if len(detected_airports) == 1 and (len(trusted_airports) >= 2 or bool(MAIN_SUBSCRIPTION_NAMES)):
        iso_ws = resolve_workspace_paths(iso_name)
        return iso_ws, f"当前仅识别到单家机场（{detected_airports[0]}）"

    if len(trusted_airports) >= 2:
        overlap = real_detected & trusted_airports
        if len(overlap) < 2:
            iso_ws = resolve_workspace_paths(iso_name)
            return (
                iso_ws,
                f"当前订阅仅命中 {len(overlap)} 家主库/已知机场（需 >=2 家才允许写主库，防止线路标签前缀绕过隔离）",
            )

    return workspace, None


def main():
    parser = argparse.ArgumentParser(description="Clash 多静态 IP 链式代理低并发测速与历史评分工具")
    parser.add_argument("--init-config", action="store_true", help="在 results/ 下生成本地隐私配置模板 bench_config.local.json")
    parser.add_argument("--client", default=None, help="指定 CLIENTS 中的客户端名称（如 verge / exclusive）")
    parser.add_argument("--controller", default=None, help="临时指定外部控制地址（如 http://127.0.0.1:9090）")
    parser.add_argument("--secret", default=None, help="临时覆盖外部控制密钥")
    parser.add_argument("--profile", default=None, help="指定数据隔离工作区名（存放于 results/profiles/<名称>/；填 main 使用主库）")
    parser.add_argument("--force-main", action="store_true", help="强制读写主聚合库 results/（跳过双层隔离保护）")
    parser.add_argument("--only-main", action="store_true", help="仅允许在主聚合订阅下执行测速，否则安全跳过（适合定时任务）")
    parser.add_argument("--target", default=None, help="指定目标静态 IP（填 Merge.yaml 中的 name 或 IP:端口）")
    parser.add_argument("--ip", default=None, help="--target 的别名（兼容旧用法）")
    parser.add_argument("--all", action="store_true", help="对当前全部静态 IP 探针测速（独立前置时并行，旧版自动串行）")
    parser.add_argument("--full", action="store_true", help="关闭分层采样，对全部存活候选节点执行全量链式测速")
    parser.add_argument("--no-prescreen", action="store_true", help="跳过阶段 0 机场前置并发粗筛，直接进入静态链式探测")
    parser.add_argument("--serial", action="store_true", help="强制多静态 IP 顺序串行测速（禁用跨 IP 并行）")
    parser.add_argument("--airport", default=None, help="强制指定本次订阅归属的机场名（适合单机场订阅；未传 --profile 时自动隔离）")
    parser.add_argument("--report-only", action="store_true", help="仅查看历史榜单并重新导出推荐文件，不执行新测速")
    parser.add_argument("--list-targets", action="store_true", help="列出全部客户端状态、生效探针与历史工作区")
    parser.add_argument("--list-airports", action="store_true", help="列出指定工作区历史数据库中的所有机场名")
    parser.add_argument(
        "--merge-airport",
        nargs=2,
        metavar=("OLD", "NEW"),
        help="将历史库中的旧机场名合并至新机场名（默认同时把节点名中的 OLD 替换为 NEW）",
    )
    parser.add_argument(
        "--replace-text",
        nargs=2,
        metavar=("OLD_TEXT", "NEW_TEXT"),
        help="配合 --merge-airport 使用，自定义节点名中的替换片段",
    )
    parser.add_argument(
        "--keep-node-name",
        action="store_true",
        help="配合 --merge-airport 使用，仅改机场归属列，不改节点名文本",
    )
    parser.add_argument("--yes", action="store_true", help="配合 --merge-airport 跳过交互确认")
    args = parser.parse_args()

    if args.init_config:
        handle_init_config()
        return

    try:
        loaded_cfg = load_local_config()
        if loaded_cfg:
            print(f"已加载本地隐私配置：{loaded_cfg}")
    except Exception as e:
        print(f"配置加载失败：{e}")
        sys.exit(1)

    target_arg = args.target or args.ip
    now_dt = datetime.datetime.now()
    now_ts = int(now_dt.timestamp())
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    total_start = time.monotonic()

    conn = None
    lock_fp = None

    try:
        # 1. 离线数据库管理命令（无需强连客户端）
        if args.list_targets or args.list_airports or args.merge_airport:
            cfg_client = find_configured_client(args.client) if args.client else None
            workspace = resolve_workspace_paths(resolve_initial_profile(args, cfg_client))
            conn = sqlite3.connect(workspace["db"])
            init_db(conn)

            if args.list_targets:
                handle_list_targets(conn, workspace, args)
            elif args.list_airports:
                handle_list_airports(conn, workspace)
            elif args.merge_airport:
                handle_merge_airport(
                    conn,
                    args.merge_airport[0],
                    args.merge_airport[1],
                    replace_pair=args.replace_text,
                    keep_node_name=args.keep_node_name,
                    auto_yes=args.yes,
                )
            return

        # 2. 仅出榜与刷新导出模式
        if args.report_only:
            active_client = None
            probes = []
            all_nodes = []
            detected_sub_name = None
            live_key_to_node = None
            report_targets = []

            try:
                active_client, probes, all_nodes, detected_sub_name = resolve_active_client(args, allow_interactive=True)
            except Exception:
                active_client = find_configured_client(args.client) if args.client else None

            if all_nodes:
                effective_airport = args.airport or (active_client.get("airport") if active_client else None)
                airport_map = build_airport_map(all_nodes, effective_airport)
                detected_airports = sorted({airport_map[n] for n in all_nodes})
                workspace, iso_reason = resolve_workspace_with_guard(
                    args, active_client, detected_sub_name, detected_airports
                )
                if iso_reason:
                    print(f"[隔离定位] {iso_reason} -> 使用工作区 {workspace['dir']}")
                live_key_to_node = {
                    make_node_key(n, airport_map[n], airport_map[n]): n
                    for n in all_nodes
                }
            else:
                workspace = resolve_workspace_paths(resolve_initial_profile(args, active_client))

            conn = sqlite3.connect(workspace["db"])
            init_db(conn)
            print(f"当前工作区：{workspace['label']} ({workspace['dir']})")

            if probes:
                if target_arg:
                    try:
                        p = match_probe_target(probes, target_arg)
                        report_targets = [{"name": p["name"], "static_ip": p["static_ip"]}]
                    except RuntimeError:
                        report_targets = [{"name": target_arg, "static_ip": target_arg}]
                else:
                    report_targets = [{"name": p["name"], "static_ip": p["static_ip"]} for p in probes]
            else:
                if target_arg:
                    report_targets = [{"name": target_arg, "static_ip": target_arg}]
                elif args.all:
                    rows = conn.execute(
                        "SELECT static_ip FROM runs GROUP BY static_ip ORDER BY MAX(tested_at) DESC"
                    ).fetchall()
                    report_targets = [{"name": r[0], "static_ip": r[0]} for r in rows]
                else:
                    row = conn.execute("SELECT static_ip FROM runs ORDER BY tested_at DESC LIMIT 1").fetchone()
                    if row:
                        report_targets = [{"name": row[0], "static_ip": row[0]}]
                if not report_targets:
                    print("当前工作区尚无历史记录，且未连接到任何可用客户端。")
                    sys.exit(1)
                print("提示：未连接在线客户端，以下为离线历史榜单。")

            export_entries = []
            for t in report_targets:
                ip_ranking = query_ip_history_ranking(conn, t["static_ip"], live_key_to_node, now_ts)
                picked, meta = select_recommended_nodes(ip_ranking)
                last_iso = get_last_tested_iso(conn, t["static_ip"]) or "无记录"
                print_single_ip_report(t["name"], t["static_ip"], [], ip_ranking, picked, meta)
                export_entries.append({
                    "name": t["name"],
                    "static_ip": t["static_ip"],
                    "last_iso": last_iso,
                    "picked": picked,
                    "meta": meta,
                })

            global_ranking, airport_summary = query_global_history_ranking(conn, live_key_to_node, now_ts)
            print_global_report(global_ranking, airport_summary)
            export_recommendations(export_entries, now_iso, workspace)
            if any(e["picked"] for e in export_entries):
                print(
                    f"\n已更新导出文件：\n"
                    f"  - YAML (Merge): {workspace['yaml']}\n"
                    f"  - JSON (Worker/FlClash): {workspace['json']}"
                )
            return

        # 3. 正常测速流程：先获取全局唯一互斥锁，再探测客户端与订阅归属
        lock_fp = acquire_global_lock()
        if lock_fp is None:
            print("检测到已有测速任务正在运行，本次已自动退出（防多进程互相切换前置节点或撞击静态 IP）。")
            return

        try:
            active_client, all_probes, all_nodes, detected_sub_name = resolve_active_client(
                args, allow_interactive=not args.only_main
            )
        except Exception as e:
            if args.only_main:
                print(f"[跳过] --only-main 模式下未连接到主客户端：{e}")
                return
            print(f"初始化失败：{e}")
            sys.exit(1)

        candidates = [
            n for n in all_nodes
            if (not INCLUDE_KEYWORDS or any(k in n for k in INCLUDE_KEYWORDS))
            and not any(k in n for k in EXCLUDE_KEYWORDS)
        ]
        if not candidates:
            print("没有符合筛选条件的候选节点。")
            sys.exit(1)

        effective_airport = args.airport or active_client.get("airport")
        airport_map = build_airport_map(all_nodes, effective_airport)
        detected_airports = sorted({airport_map[n] for n in candidates})

        workspace, iso_reason = resolve_workspace_with_guard(
            args, active_client, detected_sub_name, detected_airports
        )

        # --only-main 安全拒止：非主聚合订阅时直接跳过，不写库也不发起测速请求
        if args.only_main and not workspace["is_main"]:
            reason_text = iso_reason or f"当前客户端绑定隔离工作区 ({workspace['label']})"
            print(f"[跳过] --only-main 模式仅对主聚合订阅执行测速（拦截原因：{reason_text}），本次已安全跳过。")
            return

        if iso_reason:
            print(
                f"[隔离保护] {iso_reason}，已自动切换至独立工作区 {workspace['dir']}，"
                "不会影响主聚合库与主导出文件（确需写主库请加 --force-main）。"
            )

        sub_info = f" | 订阅：{detected_sub_name}" if detected_sub_name else ""
        print(f"已连接客户端：{active_client['name']} ({active_client['controller']}){sub_info}")
        print(f"当前工作区：{workspace['label']} ({workspace['dir']})")

        conn = sqlite3.connect(workspace["db"])
        init_db(conn)

        try:
            selected_probes = choose_probes_for_benchmark(all_probes, target_arg, args.all)
        except Exception as e:
            print(f"目标选择失败：{e}")
            sys.exit(1)

        live_key_to_node = {
            make_node_key(n, airport_map[n], airport_map[n]): n
            for n in all_nodes
        }

        # 4. 阶段 0：机场前置节点并发粗筛（不触碰静态 IP）
        if ENABLE_PHASE0_PRESCREEN and not args.no_prescreen:
            alive_delays, dead_prescreen_nodes, melted = run_phase0_prescreen(active_client, candidates)
            if melted:
                return
            alive_nodes = [n for n in candidates if n in alive_delays]
        else:
            alive_delays = {}
            dead_prescreen_nodes = []
            alive_nodes = list(candidates)

        # 5. 在主线程预生成每个静态 IP 的分层采样计划（避免工作线程并发读取 SQLite）
        plans_by_ip = {}
        for probe in selected_probes:
            sip = probe["static_ip"]
            ip_ranking = query_ip_history_ranking(conn, sip, live_key_to_node, now_ts)
            ip_run_count = get_ip_run_count(conn, sip)
            plans_by_ip[sip] = plan_stratified_candidates(
                alive_nodes=alive_nodes,
                dead_prescreen_nodes=dead_prescreen_nodes,
                alive_delays=alive_delays,
                airport_map=airport_map,
                ip_ranking=ip_ranking,
                ip_run_count=ip_run_count,
                now_ts=now_ts,
                force_full=args.full,
            )

        # 6. 调度多静态 IP 测速：所有目标拥有独立前置选择器且未指定 --serial 时跨 IP 并行
        unique_groups = {p["probe_group"] for p in selected_probes}
        can_parallel = (
            (not args.serial)
            and len(selected_probes) > 1
            and len(unique_groups) == len(selected_probes)
        )

        probe_payloads = {}
        if can_parallel:
            print(
                f"\n已启用跨静态 IP 并行调度（{len(selected_probes)} 路独立前置并行，"
                f"单静态 IP 内仍严格并发=1、间隔 {SLEEP_BETWEEN_NODES:.2f}s）"
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(selected_probes)) as pool:
                future_map = {
                    pool.submit(
                        run_benchmark_for_probe,
                        active_client,
                        probe,
                        plans_by_ip[probe["static_ip"]],
                        airport_map,
                        f"[{probe['name']}] ",
                    ): probe
                    for probe in selected_probes
                }
                for fut in concurrent.futures.as_completed(future_map):
                    probe = future_map[fut]
                    probe_payloads[probe["static_ip"]] = fut.result()
        else:
            if len(selected_probes) > 1 and not args.serial:
                print("\n提示：检测到旧版共享前置选择器（🧪 测速前置），已自动降级为多静态 IP 顺序串行。")
            for probe in selected_probes:
                probe_payloads[probe["static_ip"]] = run_benchmark_for_probe(
                    active_client,
                    probe,
                    plans_by_ip[probe["static_ip"]],
                    airport_map,
                    "",
                )

        # 7. 主线程串行提交全部 SQLite 写入，杜绝数据库写锁竞争
        tested_records_by_ip = {}
        completed_ips = set()
        for probe in selected_probes:
            sip = probe["static_ip"]
            payload = probe_payloads.get(sip)
            if payload is None:
                continue
            run_id = save_run_to_db(
                conn,
                payload["run_ts"],
                payload["run_iso"],
                sip,
                payload["peak"],
                payload["records"],
                payload["batch_median"],
            )
            print(f"\n[{probe['name']}] 已写入历史数据库（批次 #{run_id}，路径：{workspace['db']}）")
            tested_records_by_ip[sip] = payload["records"]
            completed_ips.add(sip)

        if not completed_ips:
            print("\n本轮所有目标均触发熔断保护，未写入历史数据库且未覆盖现有导出文件。")
            return

        report_ts = int(datetime.datetime.now().timestamp())
        report_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        for probe in selected_probes:
            if probe["static_ip"] not in completed_ips:
                continue
            ip_ranking = query_ip_history_ranking(conn, probe["static_ip"], live_key_to_node, report_ts)
            picked, meta = select_recommended_nodes(ip_ranking)
            print_single_ip_report(
                probe["name"],
                probe["static_ip"],
                tested_records_by_ip.get(probe["static_ip"], []),
                ip_ranking,
                picked,
                meta,
            )

        global_ranking, airport_summary = query_global_history_ranking(conn, live_key_to_node, report_ts)
        print_global_report(global_ranking, airport_summary)

        export_entries = []
        for probe in all_probes:
            ip_ranking = query_ip_history_ranking(conn, probe["static_ip"], live_key_to_node, report_ts)
            if not ip_ranking and probe["static_ip"] not in completed_ips:
                continue
            picked, meta = select_recommended_nodes(ip_ranking)
            last_iso = get_last_tested_iso(conn, probe["static_ip"]) or report_iso
            export_entries.append({
                "name": probe["name"],
                "static_ip": probe["static_ip"],
                "last_iso": last_iso,
                "picked": picked,
                "meta": meta,
            })

        export_recommendations(export_entries, report_iso, workspace)
        total_elapsed = time.monotonic() - total_start
        if any(e["picked"] for e in export_entries):
            print(
                f"\n全流程完成（总耗时 {total_elapsed:.1f}s），已更新导出文件：\n"
                f"  - YAML (Merge): {workspace['yaml']}\n"
                f"  - JSON (Worker/FlClash): {workspace['json']}"
            )
    finally:
        release_global_lock(lock_fp)
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    main()