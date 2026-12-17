<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import AppIcon from "./AppIcon.vue";
import AgentAvatar from "./AgentAvatar.vue";
import ContextMeter from "./ContextMeter.vue";
const props = defineProps({
  modelValue: String,
  generating: Boolean,
  loading: Boolean,
  welcome: Boolean,
  group: Boolean,
  webSearch: Boolean,
  members: { type: Array, default: () => [] },
  workflow: { type: String, default: "auto" },
  contextWindow: { type: Object, required: true },
});
const emit = defineEmits([
  "update:modelValue",
  "update:workflow",
  "update:webSearch",
  "send",
  "stop",
  "prompt",
  "refresh-context",
]);
// ① 快捷问题只填入当前草稿，用户确认发送后才请求后端。
const suggestions = [
  {
    icon: "idea",
    title: "梳理想法",
    prompt: "我有一个还不太清晰的想法，想和你一起梳理。",
  },
  {
    icon: "code",
    title: "一起写代码",
    prompt: "帮我梳理一下个人 Agent 项目的 SSE 对话调用链。",
  },
  {
    icon: "calendar",
    title: "安排今天",
    prompt: "帮我一起安排今天的任务，从最重要的事情开始。",
  },
];
const input = ref(null);
const menuOpen = ref(false);
const modelOpen = ref(false);
const root = ref(null);
const mentionMenu = ref(false);
const mentionQuery = computed(() => props.group ? /^\s*@([^\s]*)$/u.exec(props.modelValue || "") : null);
const candidates = computed(() => props.members.filter((member) =>
  member.name.toLowerCase().includes((mentionQuery.value?.[1] || "").toLowerCase()),
));
const showMentions = computed(() => props.group && mentionMenu.value && candidates.value.length > 0);

function editMessage(value) {
  emit("update:modelValue", value);
  mentionMenu.value = /^\s*@[^\s]*$/u.test(value);
}
function mentionMember(member) {
  // ① 点名放在消息开头。替换已有点名，保留用户已写的正文。
  const text = props.modelValue.replace(/^\s*@[^\s]+(?:\s+|$)|^\s*@$/u, "");
  emit("update:modelValue", `@${member.name} ${text}`);
  mentionMenu.value = false;
  nextTick(() => input.value?.focus());
}
function closeMenus(event) {
  // ② 点击输入区之外或按 Escape 时收起菜单，不让浮层一直遮挡对话。
  if (
    (event.type === "pointerdown" && !root.value?.contains(event.target)) ||
    event.key === "Escape"
  ) {
    menuOpen.value = false;
    modelOpen.value = false;
    mentionMenu.value = false;
  }
}
onMounted(() => {
  document.addEventListener("pointerdown", closeMenus);
  document.addEventListener("keydown", closeMenus);
});
onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", closeMenus);
  document.removeEventListener("keydown", closeMenus);
});
function submit() {
  if (props.modelValue.trim() && !props.generating && !props.loading)
    emit("send", props.modelValue);
}
function handleKeydown(event) {
  // ① 输入法选字时不发送；Enter 发送，Shift+Enter 保留多行输入。
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (showMentions.value && mentionQuery.value) {
      mentionMember(candidates.value[0]);
      return;
    }
    submit();
  }
}
watch(
  () => props.modelValue,
  async () => {
    await nextTick();
    if (input.value) {
      input.value.style.height = "auto";
      input.value.style.height = `${Math.min(input.value.scrollHeight, 180)}px`;
    }
  },
  { immediate: true },
);
function fillPrompt() {
  emit("update:modelValue", "帮我梳理一下今天最值得完成的三件事。");
  menuOpen.value = false;
  input.value?.focus();
}
defineExpose({ focus: () => input.value?.focus() });
</script>

<template>
  <div ref="root" class="composer-area">
    <form class="composer" :class="{ generating }" @submit.prevent="submit">
      <label class="sr-only" for="chat-input">发送给智能体的消息</label>
      <textarea
        id="chat-input"
        ref="input"
        :value="modelValue"
        rows="2"
        :placeholder="group ? '发送给群聊，输入 @ 点名成员…' : '有什么想聊的，尽管告诉我…'"
        @input="editMessage($event.target.value)"
        @keydown="handleKeydown"
      ></textarea>
      <div class="composer-toolbar">
        <div class="composer-tools">
          <div v-if="group" class="popover-anchor">
            <button
              type="button" class="icon-button group-mention" aria-label="点名群成员"
              :aria-expanded="showMentions" :disabled="!members.length || generating"
              @click="mentionMenu = !mentionMenu"
            >@</button>
            <div v-if="showMentions" class="tool-popover mention-popover" aria-label="群成员名单">
              <button v-for="member in candidates" :key="member.id" type="button" @click="mentionMember(member)">
                <AgentAvatar :member="member.id" :name="member.name" />
                <span>{{ member.name }}</span>
              </button>
            </div>
          </div>
          <select
            v-if="group" class="group-workflow body-5" aria-label="协作方式"
            :value="workflow" :disabled="generating"
            @change="emit('update:workflow', $event.target.value)"
          >
            <option value="auto">自动协作</option>
            <option value="parallel">并行调研</option>
            <option value="report">接力成稿</option>
          </select>
          <div v-if="!group" class="popover-anchor">
            <button
              type="button"
              class="add-button icon-button"
              aria-label="输入辅助"
              :aria-expanded="menuOpen"
              @click="
                menuOpen = !menuOpen;
                modelOpen = false;
              "
            >
              <AppIcon name="plus" :size="21" />
            </button>
            <div v-if="menuOpen" class="tool-popover">
              <button type="button" class="body-6" @click="fillPrompt">
                填入快捷问题</button
              ><button
                type="button"
                class="body-6"
                @click="
                  emit('update:modelValue', '');
                  menuOpen = false;
                "
              >
                清空输入
              </button>
            </div>
          </div>
          <button
            v-if="!group"
            type="button"
            class="web-search-toggle"
            aria-label="联网搜索"
            :aria-pressed="webSearch"
            :title="webSearch ? '关闭联网搜索' : '开启联网搜索'"
            :disabled="generating"
            @click="emit('update:webSearch', !webSearch)"
          >
            <AppIcon name="globe" :size="18" />
            <span>联网搜索</span>
          </button>
          <span class="tool-divider"></span>
          <ContextMeter
            :usage="contextWindow"
            @open="menuOpen = modelOpen = false"
            @retry="emit('refresh-context')"
          />
          <div v-if="!group" class="popover-anchor">
            <button
              type="button"
              class="model-select body-5"
              :aria-expanded="modelOpen"
              @click="
                modelOpen = !modelOpen;
                menuOpen = false;
              "
            >
              DeepSeek<AppIcon name="down" :size="14" />
            </button>
            <div v-if="modelOpen" class="tool-popover model-popover body-6">
              <strong>DeepSeek</strong>
              <p>实际模型以服务端配置为准。</p>
            </div>
          </div>
        </div>
        <div class="composer-submit">
          <span class="caption-5 keyboard-hint">Enter 发送</span>
          <button
            v-if="generating"
            type="button"
            class="send-button stop-button"
            aria-label="停止生成"
            @click="emit('stop')"
          >
            <AppIcon name="stop" :size="20" />
          </button>
          <button
            v-else
            type="submit"
            class="send-button"
            aria-label="发送消息"
            :disabled="!modelValue.trim() || loading"
          >
            <AppIcon name="send" :size="22" />
          </button>
        </div>
      </div>
    </form>
    <div v-if="welcome" class="suggestion-list">
      <button
        v-for="item in suggestions"
        :key="item.icon"
        class="suggestion"
        @click="emit('prompt', item.prompt)"
      >
        <AppIcon :name="item.icon" :size="19" />{{ item.title }}
      </button>
    </div>
    <p v-else class="composer-note caption-5">
      {{ group ? "群聊成员独立发言" : "回复由你的个人智能体生成" }}<span class="desktop-hint">
        · Shift + Enter 换行</span
      >
    </p>
  </div>
</template>
