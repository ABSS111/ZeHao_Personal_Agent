import { computed, onScopeDispose, ref, watch } from "vue";
import { api } from "../services/api.js";

const encoder = new TextEncoder();

export function useContextWindow(activeId, draft, notify) {
  const saved = ref(null);
  const pendingBytes = ref(0);
  const compressing = ref(null);
  const unavailable = ref(false);
  let version = 0;

  let retryTimer;
  async function refresh(retry = true) {
    // ① 切换会话或收到更新的快照时，丢弃迟到的旧请求，避免串用其他会话的用量。
    const request = ++version;
    clearTimeout(retryTimer);
    unavailable.value = false;
    try {
      const usage = await api(`/chat/context?thread_id=${activeId.value}`);
      if (request === version) saved.value = usage;
    } catch {
      if (request !== version) return;
      // 开发服务重启时短暂离线，自动重试一次，后续点击圆环仍可重新读取。
      if (retry) retryTimer = setTimeout(() => refresh(false), 1800);
      else unavailable.value = true;
    }
  }

  onScopeDispose(() => {
    version++;
    clearTimeout(retryTimer);
  });

  function resetPending() {
    pendingBytes.value = 0;
    compressing.value = null;
  }

  watch(
    activeId,
    () => {
      resetPending();
      saved.value = null;
      refresh();
    },
    { immediate: true },
  );

  // ② 与当前 AgentScope 文本估算方式一致，草稿在浏览器本地计算，不随输入上传。
  const draftBytes = computed(() => encoder.encode(draft.value).length);
  const contextWindow = computed(() => {
    const usage = compressing.value ?? saved.value;
    if (!usage) return { unavailable: unavailable.value };
    const bytes = pendingBytes.value + draftBytes.value;
    const extra = compressing.value ? 0 : Math.round(bytes / 4);
    return {
      ...usage,
      used_tokens: usage.used_tokens + extra,
      preview: bytes > 0 && !compressing.value,
      compressing: Boolean(compressing.value),
    };
  });

  function appendText(text) {
    // ③ 流式增量仅统计新增字节，避免每个分片都重新遍历整段回复。
    pendingBytes.value += encoder.encode(text).length;
  }

  function handleFrame({ event, data }) {
    if (event === "delta") appendText(data.delta);
    if (event === "compressing") compressing.value = data.context;
    if (event !== "done") return;
    // ④ 只在事务成功后替换用量。重放旧轮次没有附带统计时，回源查询最新快照。
    resetPending();
    clearTimeout(retryTimer);
    version++;
    saved.value = data.context ?? null;
    if (!saved.value) refresh();
    if (data.compression === "compressed")
      notify("已自动压缩上下文，聊天记录已保留");
    if (data.compression === "deferred") notify("本次未压缩，已保留完整上下文");
  }

  return { contextWindow, appendText, handleFrame, resetPending, refresh };
}
