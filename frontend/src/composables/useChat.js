import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { streamBackendChat } from "../services/chat";
import { api } from "../services/api";
import { loadWorkspace, saveWorkspace } from "../services/workspaceStorage";
import { normalizeSources } from "../services/webSources";
import { useContextWindow } from "./useContextWindow";

const createThread = (mode = "single") => ({
  id: crypto.randomUUID(),
  title: mode === "group" ? "新群聊" : "新对话",
  mode,
  messages: [],
  draft: "",
  updatedAt: Date.now(),
});

export function useChat(notify) {
  let storage;
  try {
    storage = window.localStorage;
  } catch {
    /* ① 隐私模式限制存储时继续使用内存状态。 */
  }
  const restored = loadWorkspace(storage, [createThread()]);
  const threads = ref(restored.threads);
  const activeId = ref(restored.activeId);
  const activeThread = computed(() =>
    threads.value.find((thread) => thread.id === activeId.value),
  );
  const draft = computed({
    get: () => activeThread.value.draft || "",
    set: (value) => {
      activeThread.value.draft = value;
    },
  });
  const webSearch = computed({
    get: () => activeThread.value.mode !== "group" && activeThread.value.webSearch === true,
    set: (enabled) => {
      if (activeThread.value.mode !== "group") activeThread.value.webSearch = enabled;
    },
  });
  const generatingId = ref(null);
  const context = useContextWindow(activeId, draft, notify);
  const storageError = ref("");
  const syncError = ref("");
  const loading = ref(false);
  const members = ref([]);
  let syncVersion = 0;
  let activeRun = null;
  let saveTimer;

  async function syncHistory(includeList = false) {
    const version = ++syncVersion;
    loading.value = true;
    syncError.value = "";
    try {
      // ① 获取侧边栏的历史会话列表，旧版浏览器记录和未发送草稿不上传。
      if (includeList) {
        const rows = await api("/chat/threads");
        if (version !== syncVersion) return;
        const local = new Map(threads.value.map((thread) => [thread.id, thread]));
        const remote = rows.map(({ id, title, updated_at, mode }) => {
          const thread = local.get(id) || { id, messages: [], draft: "" };
          local.delete(id);
          return Object.assign(thread, { title, mode, server: true, updatedAt: Date.parse(updated_at) });
        });
        const unsynced = [...local.values()].filter((thread) =>
          thread.draft || (!thread.server && (
            thread.mode === "group" || thread.webSearch || thread.messages.length || !remote.length
          )),
        );
        threads.value = [...remote, ...unsynced];
        if (!threads.value.length) threads.value.push(createThread());
        if (!activeThread.value) activeId.value = threads.value[0].id;
      }
      const thread = activeThread.value;
      if (!thread.server) return;
      // ② 按消息顺序加载当前会话的聊天记录，切换会话后丢弃迟到的结果。
      const rows = await api(`/chat/threads/${thread.id}/messages`);
      if (version !== syncVersion) return;
      // ③ 合并时保留只存在本地的旧消息与发送失败的轮次。
      const ids = new Set(rows.map((row) => row.turn_id));
      const local = thread.messages.filter((message) => !ids.has(message.turnId));
      const messages = rows.map(({ id, turn_id, role, content, status, speakers, target, workflow, web_search, sources }) => ({
        id, turnId: turn_id, role, content, source: "backend",
        speakers, target, workflow, webSearch: web_search === true,
        sources: role === "assistant" && status === "completed" ? normalizeSources(sources) : undefined,
        status: status === "completed" ? "done" : status === "failed" ? "error" : "stopped",
        error: status === "failed" ? "上次回复失败，请重试" : "",
      }));
      thread.messages = [
        ...local.filter((message) => !message.turnId),
        ...messages,
        ...local.filter((message) => message.turnId),
      ];
    } catch (error) {
      if (version === syncVersion) syncError.value = `历史记录同步失败：${error.message}`;
    } finally {
      if (version === syncVersion) loading.value = false;
    }
  }

  function flushStorage() {
    clearTimeout(saveTimer);
    const saved = saveWorkspace(storage, {
      threads: threads.value,
      activeId: activeId.value,
    });
    storageError.value = saved
      ? ""
      : "浏览器无法保存对话，当前页面仍可正常使用。";
  }

  watch(
    [threads, activeId],
    () => {
      // ② 合并连续增量引发的保存操作，避免每个 token 都同步序列化全部会话。
      clearTimeout(saveTimer);
      saveTimer = setTimeout(flushStorage, 180);
    },
    { deep: true, flush: "sync" },
  );

  function stop() {
    if (!activeRun) return;
    // ③ 先解除界面占用再取消请求，允许用户立即发起下一轮；旧流不能修改新状态。
    const run = activeRun;
    activeRun = null;
    generatingId.value = null;
    context.resetPending();
    if (run.reply.status === "streaming") run.reply.status = "stopped";
    for (const speech of run.reply.speakers || []) {
      if (speech.status === "streaming") speech.status = "stopped";
    }
    run.controller.abort();
    flushStorage();
  }
  function selectThread(id) {
    if (
      id === activeId.value ||
      !threads.value.some((thread) => thread.id === id)
    )
      return;
    stop();
    activeId.value = id;
    syncHistory();
  }
  function newThread(mode = "single") {
    stop();
    const empty = threads.value.find(
      (thread) => !thread.server && !thread.messages.length && (thread.mode || "single") === mode,
    );
    if (empty) {
      empty.webSearch = false;
      activeId.value = empty.id;
      syncHistory();
      return;
    }
    const thread = createThread(mode);
    threads.value.unshift(thread);
    activeId.value = thread.id;
    syncHistory();
  }

  async function runReply(thread, question, reply) {
    const run = { controller: new AbortController(), reply };
    activeRun = run;
    generatingId.value = thread.id;
    context.appendText(question.content);
    flushStorage();
    try {
      // ④ 将运行状态绑定到本次请求；切换、删除或重试后忽略迟到的旧分片。
      const options = thread.mode === "group"
        ? { mode: "group", target: question.target, workflow: question.workflow }
        : { web_search: question.webSearch === true };
      const stream = streamBackendChat(
        thread.id,
        question.content,
        run.controller.signal,
        reply.turnId,
        options,
      );
      for await (const frame of stream) {
        if (activeRun !== run || run.controller.signal.aborted) break;
        thread.server = true;
        context.handleFrame(frame);
        if (frame.event === "start") reply.replyId = frame.data.reply_id;
        if (frame.event === "delta") reply.content += frame.data.delta;
        if (reply.speakers && ["member_start", "member_delta", "member"].includes(frame.event))
          mergeMemberFrame(reply.speakers, frame);
        if (frame.event === "group_notice") notify(frame.data.message);
        if (frame.event === "done") {
          // ⑤ 来源随成功结束帧确认，并绑定到当前回复；中断或失败轮次不展示来源。
          reply.sources = frame.data.sources;
          reply.status = "done";
          reply.finishedReason = frame.data.finished_reason;
        }
      }
    } catch (error) {
      // ⑥ 保留已收到的文字，区分主动停止和失败；不把网络异常当作成功回复。
      if (activeRun === run) {
        if (error.name === "AbortError") reply.status = "stopped";
        else {
          reply.status = "error";
          reply.error = error.message || "回复失败，请重试";
        }
        for (const speech of reply.speakers || []) {
          if (speech.status === "streaming") speech.status = reply.status;
        }
      }
    } finally {
      if (activeRun === run) {
        activeRun = null;
        generatingId.value = null;
        context.resetPending();
      }
      flushStorage();
    }
  }

  function mergeMemberFrame(speakers, frame) {
    // ① 按发言 ID 合并开始、正文和结束帧，同一成员的头像在原位置接续正文。
    const incoming = frame.event === "member" ? frame.data.speech : frame.data;
    const index = speakers.findIndex((item) => item.id === incoming.id);
    if (frame.event === "member" && incoming.status === "done" && !incoming.content) {
      if (index !== -1) speakers.splice(index, 1);
      return;
    }
    if (index === -1) {
      speakers.push({
        id: incoming.id, speaker: incoming.speaker, name: incoming.name, content: "", status: "streaming",
      });
    }
    const speech = speakers[index === -1 ? speakers.length - 1 : index];
    if (frame.event === "member") Object.assign(speech, incoming);
    if (frame.event === "member_delta") speech.content += incoming.delta;
  }

  async function send(message, workflow = "auto") {
    if (typeof message !== "string" || !message.trim() || activeRun || loading.value) return;
    const thread = activeThread.value;
    const group = thread.mode === "group";
    const mention = group ? /^\s*@([^\s]+)(?:\s|$)/u.exec(message) : null;
    const target = mention ? members.value.find((member) => member.name === mention[1])?.id : null;
    if (mention && !target) {
      notify("请选择群聊中可用的成员");
      return;
    }
    if (mention && !message.slice(mention[0].length).trim()) {
      notify("请输入要向该成员提问的内容");
      return;
    }
    const turnId = crypto.randomUUID();
    if (!thread.messages.length) thread.title = message.trim().slice(0, 22);
    thread.updatedAt = Date.now();
    thread.messages.push({
      id: crypto.randomUUID(),
      turnId,
      role: "user",
      content: message,
      status: "done",
      target,
      workflow,
      // ① 随用户消息记录发送时的选项，开关随后变化也不会改变这轮的重试行为。
      webSearch: webSearch.value,
    });
    thread.messages.push({
      id: crypto.randomUUID(),
      turnId,
      role: "assistant",
      content: "",
      status: "streaming",
      source: "backend",
      speakers: group ? [] : undefined,
    });
    const reply = thread.messages.at(-1);
    thread.draft = "";
    return runReply(thread, thread.messages.at(-2), reply);
  }

  async function retry(replyId) {
    if (activeRun || loading.value) return;
    const thread = activeThread.value;
    const index = thread.messages.findIndex(
      (message) => message.id === replyId,
    );
    const reply = thread.messages[index];
    const userMessage = thread.messages[index - 1];
    if (
      !reply ||
      index !== thread.messages.length - 1 ||
      reply.role !== "assistant" ||
      !["error", "stopped"].includes(reply.status) ||
      userMessage?.role !== "user"
    )
      return;
    // ⑦ 重试只替换对应回复，保留原用户消息及其他轮次，避免重复插入问题。
    userMessage.turnId ??= crypto.randomUUID();
    Object.assign(reply, {
      turnId: userMessage.turnId,
      content: "",
      error: "",
      status: "streaming",
      finishedReason: undefined,
      sources: undefined,
      source: "backend",
      speakers: thread.mode === "group" ? [] : undefined,
    });
    thread.updatedAt = Date.now();
    return runReply(thread, userMessage, reply);
  }

  async function deleteThread(id) {
    // ① 不抢占生成中的回复，也不和初始化时的历史列表同步竞争。
    const thread = threads.value.find((item) => item.id === id);
    if (!thread) return;
    if (generatingId.value === id) throw new Error("请先停止生成或等待回复完成");
    if (loading.value) throw new Error("正在同步历史会话，请稍后重试");

    // ② 未发送的本地空会话无需调用后端。发送中断的轮次也可能已经落库。
    if (thread.server || thread.messages.some((message) => message.turnId)) {
      try {
        await api(`/chat/threads/${id}`, "DELETE");
      } catch (error) {
        // 其他窗口已删除或上次响应丢失时，允许清理本地副本；其他错误保留原会话。
        if (error.status !== 404) throw error;
      }
    }

    // ③ 仅删除当前会话时才切换页面，立即持久化目录，避免刷新恢复已删除的草稿。
    threads.value = threads.value.filter((thread) => thread.id !== id);
    if (!threads.value.length) threads.value.push(createThread());
    if (activeId.value === id) {
      activeId.value = threads.value[0].id;
      syncHistory();
    }
    flushStorage();
    notify("会话已删除");
  }

  onMounted(() => {
    window.addEventListener("pagehide", flushStorage);
    syncHistory(true);
    api("/chat/agents").then((rows) => { members.value = rows; }).catch(() => {});
  });
  onBeforeUnmount(() => {
    syncVersion++;
    // ⑧ 离开页面前保存最新草稿和回复，并释放定时器、请求与事件监听。
    stop();
    flushStorage();
    window.removeEventListener("pagehide", flushStorage);
  });

  return {
    threads,
    activeId,
    activeThread,
    members,
    contextWindow: context.contextWindow,
    refreshContext: context.refresh,
    draft,
    webSearch,
    generatingId,
    storageError: computed(() => syncError.value || storageError.value),
    loading,
    selectThread,
    newThread,
    send,
    retry,
    stop,
    deleteThread,
    isGenerating: computed(() => generatingId.value === activeId.value),
  };
}
