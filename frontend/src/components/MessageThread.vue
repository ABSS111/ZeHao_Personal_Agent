<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { marked } from "marked";
import DOMPurify from "dompurify";
import BrandMark from "./BrandMark.vue";
import AgentAvatar from "./AgentAvatar.vue";
import AppIcon from "./AppIcon.vue";
const props = defineProps({
  messages: Array,
  threadId: String,
  generating: Boolean,
  openSourceKey: String,
});
const emit = defineEmits(["retry", "notice", "open-sources"]);
// ① 轮次负责重试与持久化，公开发言按各自的身份显示在群聊时间线上。
const visibleMessages = computed(() => props.messages.flatMap((message) => {
  if (!message.speakers?.length) {
    return message.speakers && message.status === "streaming" ? [] : [message];
  }
  const speeches = message.speakers.map((speech) => ({ ...speech, role: "assistant" }));
  return ["error", "stopped"].includes(message.status)
    ? [...speeches, { ...message, content: "" }]
    : speeches;
}));
const isMemberThinking = (message) =>
  message.speaker && message.status === "streaming" && !message.content.trim();
const bottom = ref(null);
const copiedId = ref(null);
let scrollParent;
let copyTimer;
let followLatest = true;
const finishedLabels = {
  length: "本次回复已达到长度限制",
  interrupted: "本次回复已中断",
  exceed_max_iters: "本次回复已达到处理次数限制",
};

function trackScroll() {
  // ① 用户向上阅读时暂停跟随；回到距离底部 80px 内后继续自动跟随。
  followLatest =
    scrollParent.scrollHeight -
      scrollParent.scrollTop -
      scrollParent.clientHeight <
    80;
}
onMounted(() => {
  scrollParent = bottom.value.closest(".chat-stage");
  scrollParent?.addEventListener("scroll", trackScroll, { passive: true });
});
onBeforeUnmount(() => {
  scrollParent?.removeEventListener("scroll", trackScroll);
  clearTimeout(copyTimer);
});
// ② 模型及本地历史都属于外部文本，Markdown 转 HTML 后统一净化，避免脚本注入。
const markdown = (text) =>
  DOMPurify.sanitize(marked.parse(text, { breaks: true }));
watch(
  () => [
    props.threadId,
    props.messages.at(-1)?.id,
    props.messages.at(-1)?.content,
    props.messages.at(-1)?.status,
    props.messages.at(-1)?.speakers?.map((speech) => `${speech.id}:${speech.status}:${speech.content.length}`).join(","),
  ],
  async (value, previous) => {
    // ③ 切换会话或发送新问题时展示最新消息，普通流式更新尊重用户的阅读位置。
    if (value[0] !== previous?.[0] || value[1] !== previous?.[1])
      followLatest = true;
    await nextTick();
    if (followLatest && scrollParent)
      scrollParent.scrollTop = scrollParent.scrollHeight;
  },
  { immediate: true },
);
async function copy(message) {
  try {
    await navigator.clipboard.writeText(message.content);
    copiedId.value = message.id;
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      copiedId.value = null;
    }, 1800);
  } catch {
    emit("notice", "复制失败，你可以选中文本后手动复制。");
  }
}
</script>

<template>
  <section
    class="message-thread"
    aria-label="聊天消息"
    aria-live="polite"
    aria-relevant="additions text"
  >
    <article
      v-for="message in visibleMessages"
      :key="message.role === 'assistant' && message.turnId ? `reply-${message.turnId}` : message.id"
      class="message"
      :class="[message.role, { 'member-message': message.speaker, 'is-thinking': isMemberThinking(message) }]"
    >
      <template v-if="message.role === 'user'"
        ><div class="user-bubble body-3">{{ message.content }}</div></template
      >
      <template v-else>
        <div class="assistant-label">
          <AgentAvatar v-if="message.speaker" :member="message.speaker" :name="message.name" />
          <BrandMark v-else small /><strong class="title-4">{{ message.name || "ZeHao" }}</strong
          ><span v-if="isMemberThinking(message)" class="member-thinking caption-5">
            正在思考<span class="thinking-dots" aria-hidden="true"><i></i><i></i><i></i></span>
          </span><span v-else-if="!message.speaker" class="assistant-caption caption-5">{{
            message.source === "local" ? "本地历史记录" : "个人智能体"
          }}</span>
        </div>
        <div
          v-if="message.content && !isMemberThinking(message)"
          class="markdown body-3"
          v-html="markdown(message.content)"
        ></div>
        <div
          v-else-if="message.status === 'streaming' && !message.speaker"
          class="typing"
          aria-label="正在生成回复"
        >
          <span></span><span></span><span></span>
        </div>
        <button
          v-if="message.status === 'done' && message.sources?.length"
          type="button"
          class="source-chip caption-4"
          :aria-expanded="openSourceKey === (message.turnId || message.id)"
          :aria-controls="openSourceKey === (message.turnId || message.id) ? 'web-sources-panel' : undefined"
          @click="emit('open-sources', message.turnId || message.id, $event.currentTarget)"
        >
          <AppIcon name="link" :size="14" />
          <span>{{ message.sources.length }} 个网页</span>
        </button>
        <p v-if="message.status === 'stopped'" class="reply-status caption-5">
          已停止生成
        </p>
        <button
          v-if="message.status === 'stopped' && message.id === messages.at(-1)?.id"
          class="retry-button button-sm"
          :disabled="generating"
          @click="emit('retry', message.id)"
        >
          <AppIcon name="retry" :size="16" />重新生成
        </button>
        <p
          v-if="
            message.finishedReason && message.finishedReason !== 'completed'
          "
          class="reply-status caption-5"
        >
          {{ finishedLabels[message.finishedReason] || "本次回复已结束" }}
        </p>
        <div v-if="message.status === 'error'" class="reply-error body-6">
          <p>{{ message.error || "该成员本次未能完成回复" }}</p>
          <button
            v-if="message.id === messages.at(-1)?.id"
            class="retry-button button-sm"
            :disabled="generating"
            @click="emit('retry', message.id)"
          >
            <AppIcon name="retry" :size="16" />重新尝试
          </button>
        </div>
        <div
          v-if="message.content && message.status !== 'streaming'"
          class="message-actions"
        >
          <button
            class="icon-button"
            :aria-label="copiedId === message.id ? '已复制回复' : '复制回复'"
            @click="copy(message)"
          >
            <AppIcon
              :name="copiedId === message.id ? 'check' : 'copy'"
              :size="17"
            /></button
          ><span v-if="copiedId === message.id" class="caption-5">已复制</span>
        </div>
      </template>
    </article>
    <div ref="bottom" class="scroll-anchor"></div>
  </section>
</template>
