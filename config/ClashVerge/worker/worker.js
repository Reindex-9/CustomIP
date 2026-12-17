// =========================================================================
// FlClash 远程脚本动态注入 Worker - 最近更新 2026-12-17, 适配 Scripts v4.0.0 及以上 (KV + 上游边缘缓存)
// =========================================================================
// 绑定与变量配置（Settings -> Bindings / Variables and Secrets）：
//   CONFIG_KV       [KV 绑定]  绑定存放 PRIVATE_CONFIG 的 KV 命名空间（优先读取）
//   ACCESS_TOKEN    [Secret]   32 位以上随机访问密钥（仅用字母与数字）
//   GITHUB_RAW_URL  [Text]     GitHub 公开脚本的 raw.githubusercontent.com 直链
//   PRIVATE_CONFIG  [可选回退] 未绑定 CONFIG_KV 时，读取环境变量中的 JSON 对象
// 调试参数：追加 &refresh=1 可强制跳过边缘缓存同步回源 GitHub
// =========================================================================

// 与公开脚本 [1] 区完全一致的注入占位符（严格要求在脚本中仅出现一次）
const PLACEHOLDER = "/*__REMOTE_STATIC_CONFIG__*/null";
// KV 中存放私密 JSON 的键名
const KV_CONFIG_KEY = "PRIVATE_CONFIG";

// 仅缓存公开上游脚本本身（不含任何私密凭据），降低回源等待时间
const UPSTREAM_REVALIDATE_SEC = 60;      // 超过 60 秒命中后，后台异步按 ETag 校验更新
const UPSTREAM_CACHE_MAX_AGE_SEC = 86400; // 公开脚本在边缘缓存的最长保留时间（24 小时）

export default {
  async fetch(request, env, ctx) {
    // 1. 仅放行 GET / HEAD 请求，其余方法直接返回 404 减少接口暴露面
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Not Found", { status: 404 });
    }

    // 2. URL 查询参数鉴权（恒定时间哈希比对，防时序侧信道探测）
    const url = new URL(request.url);
    const token = url.searchParams.get("token") || "";
    if (!env.ACCESS_TOKEN || !(await safeEqual(token, env.ACCESS_TOKEN))) {
      return new Response("Not Found", { status: 404 });
    }

    // 3. 读取私密配置：已绑定 KV 时独占读取 KV，避免残留旧环境变量导致串值
    if (!env.GITHUB_RAW_URL) {
      return new Response("Server configuration error: missing GITHUB_RAW_URL", { status: 500 });
    }

    let rawPrivateConfig;
    if (env.CONFIG_KV) {
      rawPrivateConfig = await env.CONFIG_KV.get(KV_CONFIG_KEY);
      if (!rawPrivateConfig) {
        return new Response("PRIVATE_CONFIG not found in CONFIG_KV", { status: 500 });
      }
    } else if (env.PRIVATE_CONFIG) {
      rawPrivateConfig = env.PRIVATE_CONFIG;
    } else {
      return new Response("Server configuration error: missing config source", { status: 500 });
    }

    // 4. 校验私密配置 JSON 合法性（必须为普通对象）
    let parsedConfig;
    try {
      parsedConfig = JSON.parse(rawPrivateConfig);
    } catch {
      return new Response("Invalid PRIVATE_CONFIG JSON", { status: 500 });
    }
    if (!parsedConfig || typeof parsedConfig !== "object" || Array.isArray(parsedConfig)) {
      return new Response("PRIVATE_CONFIG must be a JSON object", { status: 500 });
    }

    // 5. 获取公开上游脚本（优先命中边缘缓存 + 后台 ETag 异步校验，?refresh=1 强制穿透回源）
    const refreshParam = (url.searchParams.get("refresh") || "").trim().toLowerCase();
    const forceRefresh = refreshParam === "1" || refreshParam === "true";

    const upstreamResult = await loadPublicScript(env.GITHUB_RAW_URL, forceRefresh, ctx);
    if (!upstreamResult.ok) {
      return new Response(upstreamResult.error, { status: upstreamResult.status });
    }

    // 6. 严格单次定位占位符并拼接注入（避免 replace 触发密码中 $& / $' 等正则转义）
    const parts = upstreamResult.text.split(PLACEHOLDER);
    if (parts.length !== 2) {
      return new Response(
        parts.length < 2
          ? "Placeholder not found in upstream script"
          : "Duplicate placeholder in upstream script",
        { status: 500 }
      );
    }

    // 转义行分隔符防止极少数旧版 JS 引擎解析字面量报错
    const serializedConfig = JSON.stringify(parsedConfig)
      .replace(/\u2028/g, "\\u2028")
      .replace(/\u2029/g, "\\u2029");

    const mergedScript = parts[0] + serializedConfig + parts[1];

    // 7. 严禁 CDN 与中间代理缓存含私密凭据的最终响应正文
    return new Response(request.method === "HEAD" ? null : mergedScript, {
      status: 200,
      headers: {
        "Content-Type": "application/javascript; charset=utf-8",
        "Cache-Control": "no-store, private",
        "X-Upstream-Cache": upstreamResult.cacheStatus
      }
    });
  }
};

// --- 上游公开脚本边缘缓存工具 ----------------------------------------------

function buildCacheEntry(scriptText, etag, lastModified) {
  const headers = new Headers({
    "Content-Type": "application/javascript; charset=utf-8",
    "Cache-Control": `public, max-age=${UPSTREAM_CACHE_MAX_AGE_SEC}`,
    "X-Fetched-At": String(Date.now())
  });
  if (etag) headers.set("ETag", etag);
  if (lastModified) headers.set("Last-Modified", lastModified);
  return new Response(scriptText, { status: 200, headers });
}

async function fetchUpstreamOrigin(rawUrl, conditionalHeaders = {}, bustCache = false) {
  const targetUrl = new URL(rawUrl);
  const headers = {
    "User-Agent": "FlClash-Script-Merger",
    "Cache-Control": "no-cache",
    ...conditionalHeaders
  };
  if (bustCache) {
    targetUrl.searchParams.set("_cb", String(Date.now()));
    headers["Pragma"] = "no-cache";
  }
  return fetch(targetUrl.toString(), {
    cf: { cacheTtl: 0, cacheEverything: false },
    headers
  });
}

async function loadPublicScript(rawUrl, forceRefresh, ctx) {
  const cache = typeof caches !== "undefined" ? caches.default : null;
  const cacheKey = new Request(rawUrl, { method: "GET" });

  if (cache && !forceRefresh) {
    try {
      const cached = await cache.match(cacheKey);
      if (cached) {
        const scriptText = await cached.text();
        const fetchedAt = Number(cached.headers.get("X-Fetched-At") || 0);
        const ageMs = Date.now() - fetchedAt;

        if (ageMs >= UPSTREAM_REVALIDATE_SEC * 1000 && ctx && typeof ctx.waitUntil === "function") {
          ctx.waitUntil(
            revalidateUpstream(
              cache,
              cacheKey,
              rawUrl,
              scriptText,
              cached.headers.get("ETag"),
              cached.headers.get("Last-Modified")
            )
          );
          return { ok: true, text: scriptText, cacheStatus: "STALE" };
        }
        return { ok: true, text: scriptText, cacheStatus: "HIT" };
      }
    } catch {
      // Cache API 不可用时静默回退直接回源
    }
  }

  let upstream;
  try {
    upstream = await fetchUpstreamOrigin(rawUrl, {}, forceRefresh);
  } catch {
    return { ok: false, status: 502, error: "Upstream fetch failed" };
  }
  if (!upstream.ok) {
    return { ok: false, status: 502, error: `Upstream error: ${upstream.status}` };
  }

  const scriptText = await upstream.text();

  // 仅当公开脚本占位符校验合法时写入边缘缓存，防止损坏提交污染缓存
  if (cache && scriptText.split(PLACEHOLDER).length === 2) {
    const entry = buildCacheEntry(
      scriptText,
      upstream.headers.get("ETag"),
      upstream.headers.get("Last-Modified")
    );
    const putTask = cache.put(cacheKey, entry).catch(() => {});
    if (ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(putTask);
    } else {
      await putTask;
    }
  }

  return {
    ok: true,
    text: scriptText,
    cacheStatus: forceRefresh ? "BYPASS" : "MISS"
  };
}

async function revalidateUpstream(cache, cacheKey, rawUrl, cachedText, etag, lastModified) {
  const cond = {};
  if (etag) cond["If-None-Match"] = etag;
  if (lastModified) cond["If-Modified-Since"] = lastModified;

  try {
    const resp = await fetchUpstreamOrigin(rawUrl, cond);
    if (resp.status === 304) {
      await cache.put(cacheKey, buildCacheEntry(cachedText, etag, lastModified));
      return;
    }
    if (!resp.ok) return;

    const freshText = await resp.text();
    if (freshText.split(PLACEHOLDER).length !== 2) return;

    await cache.put(
      cacheKey,
      buildCacheEntry(
        freshText,
        resp.headers.get("ETag") || etag,
        resp.headers.get("Last-Modified") || lastModified
      )
    );
  } catch {
    // 后台刷新失败时保留现有健康缓存，等待下次请求再试
  }
}

// --- 安全比对工具 ---------------------------------------------------------

// 对输入做 SHA-256 归一化后再逐字节异或，消除不同长度字符串的比对耗时差异
async function safeEqual(a, b) {
  const encoder = new TextEncoder();
  const hashA = new Uint8Array(
    await crypto.subtle.digest("SHA-256", encoder.encode(a))
  );
  const hashB = new Uint8Array(
    await crypto.subtle.digest("SHA-256", encoder.encode(b))
  );
  let diff = 0;
  for (let i = 0; i < hashA.length; i++) {
    diff |= hashA[i] ^ hashB[i];
  }
  return diff === 0;
}