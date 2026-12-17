/** 清理流式、历史和本地缓存中的来源数据，链接与展示字段使用同一份名单。 */
export function normalizeSources(rows) {
  if (!Array.isArray(rows)) return [];
  const sources = new Map();
  for (const row of rows) {
    if (typeof row?.url !== "string" || row.url.length > 2048) continue;
    let url;
    try {
      url = new URL(row.url);
    } catch {
      continue;
    }
    // ① 站点名称从经过校验的 URL 获取，所有字段均以纯文本显示。
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) continue;
    url.hash = "";
    if (sources.has(url.href)) continue;
    sources.set(url.href, {
      url: row.url,
      domain: url.hostname,
      title: typeof row.title === "string" ? row.title.slice(0, 250) : "",
      snippet: typeof row.snippet === "string" ? row.snippet.slice(0, 280) : "",
      status: row.status === "extracted" ? "extracted" : "search_result",
      published_at: typeof row.published_at === "string" && /^\d{4}-\d{2}-\d{2}$/.test(row.published_at)
        ? row.published_at : undefined,
    });
  }
  return [...sources.values()];
}
