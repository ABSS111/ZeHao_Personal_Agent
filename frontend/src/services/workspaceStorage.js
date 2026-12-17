import { normalizeSources } from "./webSources.js";

export const WORKSPACE_KEY = "zehao.workspace.v2";
const LEGACY_KEY = "zehao.chat.demo.v1";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function loadWorkspace(storage, fallbackThreads) {
  const fallback = {
    threads: fallbackThreads,
    activeId: fallbackThreads[0].id,
  };
  if (!storage) return fallback;
  try {
    // ① 优先读取完整工作区；兼容旧版本会话数组，不丢弃已有记录及草稿。
    const workspace = JSON.parse(storage.getItem(WORKSPACE_KEY));
    const saved = workspace?.threads ?? JSON.parse(storage.getItem(LEGACY_KEY));
    if (!Array.isArray(saved)) return fallback;
    const seen = new Set();
    const threads = saved
      .filter((thread) => {
        if (
          !thread ||
          !UUID.test(thread.id) ||
          seen.has(thread.id) ||
          typeof thread.title !== "string" ||
          !Array.isArray(thread.messages)
        )
          return false;
        seen.add(thread.id);
        return true;
      })
      .map((thread) => ({
        id: thread.id,
        server: Boolean(thread.server),
        mode: thread.mode === "group" ? "group" : "single",
        webSearch: thread.mode !== "group" && thread.webSearch === true,
        title: thread.title || "新对话",
        draft: typeof thread.draft === "string" ? thread.draft : "",
        updatedAt: Number.isFinite(thread.updatedAt)
          ? thread.updatedAt
          : Date.now(),
        messages: thread.messages
          .filter(
            (message) =>
              message &&
              ["user", "assistant"].includes(message.role) &&
              typeof message.content === "string",
          )
          .map(({ mode, ...message }) => ({
            ...message,
            sources: message.role === "assistant" && message.status === "done"
              ? normalizeSources(message.sources) : undefined,
            // ② 旧的本地生成内容只作为历史记录，移除旧模式开关且不冒充后端回复。
            source:
              message.source === "local" || mode === "demo"
                ? "local"
                : "backend",
            id:
              typeof message.id === "string" ? message.id : crypto.randomUUID(),
            // ③ 刷新后无法恢复旧网络连接，未完成回复明确标记为已停止。
            status:
              message.status === "streaming"
                ? "stopped"
                : ["done", "error", "stopped"].includes(message.status)
                  ? message.status
                  : "done",
            speakers: Array.isArray(message.speakers)
              ? message.speakers.filter((speech) =>
                  speech && typeof speech.id === "string" && typeof speech.name === "string"
                  && typeof speech.content === "string",
                ).map((speech) => ({
                  ...speech, status: speech.status === "streaming" ? "stopped" : speech.status,
                }))
              : undefined,
          })),
      }));
    if (!threads.length) return fallback;
    return {
      threads,
      activeId: threads.some((thread) => thread.id === workspace?.activeId)
        ? workspace.activeId
        : threads[0].id,
    };
  } catch {
    // ④ 存储受限或数据损坏时仍允许打开工作台，避免整个聊天页面白屏。
    return fallback;
  }
}

export function saveWorkspace(storage, workspace) {
  try {
    if (!storage) return false;
    storage.setItem(WORKSPACE_KEY, JSON.stringify(workspace));
    return true;
  } catch {
    // ① 容量不足不会中断回复，由页面显示未能保存的提示。
    return false;
  }
}
