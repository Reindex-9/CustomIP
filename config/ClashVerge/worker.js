// =========================================================================
// FlClash 远程脚本动态注入 Worker (Cloudflare Workers配置) - 适配 Scripts v3.4.2 及以上版本
// =========================================================================
// 环境变量配置（Settings -> Variables and Secrets）：
//   ACCESS_TOKEN    [Secret] 32 位以上随机访问密钥（仅用字母与数字）
//   GITHUB_RAW_URL  [Text]   GitHub 公开脚本的 raw.githubusercontent.com 直链
//   PRIVATE_CONFIG  [Secret] 私密覆写配置 JSON 对象（结构见下方模板）
// =========================================================================

// 与公开脚本 [1] 区完全一致的注入占位符（严格要求在脚本中仅出现一次）
const PLACEHOLDER = "/*__REMOTE_STATIC_CONFIG__*/null";

export default {
  async fetch(request, env) {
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

    // 3. 校验必需环境变量与 PRIVATE_CONFIG JSON 合法性（必须为普通对象）
    if (!env.GITHUB_RAW_URL || !env.PRIVATE_CONFIG) {
      return new Response("Server configuration error", { status: 500 });
    }

    let parsedConfig;
    try {
      parsedConfig = JSON.parse(env.PRIVATE_CONFIG);
    } catch {
      return new Response("Invalid PRIVATE_CONFIG JSON", { status: 500 });
    }
    if (!parsedConfig || typeof parsedConfig !== "object" || Array.isArray(parsedConfig)) {
      return new Response("PRIVATE_CONFIG must be a JSON object", { status: 500 });
    }

    // 4. 拉取 GitHub 公开脚本（禁用 Cloudflare 边缘缓存，确保及时同步上游更新）
    const upstream = await fetch(env.GITHUB_RAW_URL, {
      cf: { cacheTtl: 0 },
      headers: { "User-Agent": "FlClash-Script-Merger" }
    });
    if (!upstream.ok) {
      return new Response(`Upstream error: ${upstream.status}`, { status: 502 });
    }

    const scriptText = await upstream.text();

    // 5. 严格单次定位占位符并拼接注入（避免 replace 触发密码中 $& / $' 等正则转义）
    const parts = scriptText.split(PLACEHOLDER);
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

    // 6. 禁止 CDN 与中间代理缓存含私密凭据的响应正文
    return new Response(request.method === "HEAD" ? null : mergedScript, {
      status: 200,
      headers: {
        "Content-Type": "application/javascript; charset=utf-8",
        "Cache-Control": "no-store, private"
      }
    });
  }
};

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