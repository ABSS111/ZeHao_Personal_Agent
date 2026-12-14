<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import AppSidebar from "./components/AppSidebar.vue";
import WelcomePanel from "./components/WelcomePanel.vue";
import ChatComposer from "./components/ChatComposer.vue";
import MessageThread from "./components/MessageThread.vue";
import AppIcon from "./components/AppIcon.vue";
import AppDialog from "./components/AppDialog.vue";
import MemoryPanel from "./components/MemoryPanel.vue";
import { useChat } from "./composables/useChat";

const {
  threads,
  activeId,
  activeThread,
  members,
  contextWindow,
  refreshContext,
  draft,
  storageError,
  loading,
  isGenerating,
  selectThread,
  newThread,
  send,
  retry,
  stop,
  deleteThread,
} = useChat(notify);
const sidebarOpen = ref(false);
const collapsed = ref(false);
const hasMessages = computed(() => activeThread.value.messages.length > 0);
const settingsOpen = ref(false);
const dark = ref(false);
const toast = ref("");
const composer = ref(null);
const groupWorkflow = ref("auto");
const isGroup = computed(() => activeThread.value.mode === "group");
let toastTimer;

function notify(message) {
  toast.value = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toast.value = "";
  }, 3500);
}
function sendMessage(value) {
  if (!value?.trim() || isGenerating.value) return;
  send(value, groupWorkflow.value);
}
function choosePrompt(value) {
  draft.value = value;
  composer.value?.focus();
}
async function createConversation(mode = "single") {
  // ① 复用空会话，等移动端抽屉关闭后再将焦点移至输入框。
  newThread(mode);
  groupWorkflow.value = "auto";
  sidebarOpen.value = false;
  await nextTick();
  composer.value?.focus();
}
function tryGroupWorkflow() {
  groupWorkflow.value = "report";
  choosePrompt("结合 AgentScope 官方能力和当前项目，整理一份多 Agent 群聊方案。");
}
function toggleTheme() {
  dark.value = !dark.value;
  try {
    localStorage.setItem("zehao.theme", dark.value ? "dark" : "light");
  } catch {
    /* ① 主题存储失败不影响当前界面切换。 */
  }
}
function onEscape(event) {
  if (event.key === "Escape") {
    sidebarOpen.value = false;
    settingsOpen.value = false;
  }
}
onMounted(() => {
  try {
    dark.value = localStorage.getItem("zehao.theme") === "dark";
  } catch {
    /* ② 存储不可用时使用默认浅色主题。 */
  }
  document.addEventListener("keydown", onEscape);
});
onBeforeUnmount(() => {
  stop();
  clearTimeout(toastTimer);
  document.removeEventListener("keydown", onEscape);
});
</script>

<template>
  <div class="app-shell" :class="{ dark }">
    <a class="skip-link" href="#chat-input">跳到消息输入框</a>
    <AppSidebar
      :threads="threads"
      :active-id="activeId"
      :open="sidebarOpen"
      :collapsed="collapsed"
      @collapse="collapsed = true"
      @new="createConversation"
      @new-group="createConversation('group')"
      @select="selectThread"
      @close="sidebarOpen = false"
      @settings="
        sidebarOpen = false;
        settingsOpen = true;
      "
      :delete-thread="deleteThread"
    />
    <main
      class="workspace"
      :class="{ 'has-messages': hasMessages }"
      :inert="sidebarOpen || settingsOpen"
    >
      <header class="workspace-header">
        <div class="workspace-title">
          <button
            class="icon-button sidebar-toggle"
            aria-label="打开会话列表"
            :aria-expanded="sidebarOpen"
            @click="sidebarOpen = true"
          >
            <AppIcon name="sidebar" :size="22" />
          </button>
          <button
            v-if="collapsed"
            class="icon-button desktop-toggle"
            aria-label="展开侧栏"
            @click="collapsed = false"
          >
            <AppIcon name="sidebar" :size="22" />
          </button>
          <span class="title-3">{{ isGroup ? "Agent 群聊" : "个人工作台" }}</span>
        </div>
        <div class="header-actions">
          <button class="group-entry button-sm" type="button" @click="createConversation('group')">
            <AppIcon name="chat" :size="17" />新群聊
          </button>
          <button
            class="icon-button theme-toggle"
            :aria-label="dark ? '切换浅色主题' : '切换深色主题'"
            @click="toggleTheme"
          >
            <AppIcon :name="dark ? 'sun' : 'moon'" :size="21" />
          </button>
          <button
            class="icon-button"
            aria-label="新对话"
            title="新对话"
            @click="createConversation()"
          >
            <AppIcon name="compose" :size="21" />
          </button>
        </div>
      </header>
      <div v-if="hasMessages" class="chat-stage">
        <MessageThread
          :messages="activeThread.messages"
          :thread-id="activeId"
          :generating="isGenerating"
          @retry="retry"
          @notice="notify"
        />
      </div>
      <section v-else-if="isGroup" class="group-welcome" aria-label="Agent 群聊介绍">
        <h1>邀请合适的 Agent 一起完成任务</h1>
        <p class="body-5">发消息让 Chat 协调，或用 @ 直接点名一位成员。</p>
        <div v-if="members.length" class="group-members">
          <button
            v-for="member in members" :key="member.id" class="group-member" type="button"
            @click="choosePrompt('@' + member.name + ' ')"
          >
            <span :class="['member-avatar', 'member-' + member.id]">{{ member.name.slice(0, 1) }}</span>
            <strong>{{ member.name }}</strong>
            <span class="member-description">{{ member.description }}</span>
          </button>
        </div>
        <button v-if="members.length" type="button" class="group-example button-sm" @click="tryGroupWorkflow">
          <AppIcon name="idea" :size="18" />试试多人协作
        </button>
      </section>
      <WelcomePanel v-else />
      <p v-if="storageError" class="storage-warning caption-5" role="status">
        {{ storageError }}
      </p>
      <ChatComposer
        ref="composer"
        :loading="loading"
        :welcome="!hasMessages && !isGroup"
        :group="isGroup"
        :members="members"
        v-model:workflow="groupWorkflow"
        :context-window="contextWindow"
        @refresh-context="refreshContext()"
        @prompt="choosePrompt"
        v-model="draft"
        :generating="isGenerating"
        @send="sendMessage"
        @stop="stop"
      />
    </main>
    <Transition name="toast"
      ><div v-if="toast" class="toast-message body-6" role="status">
        <AppIcon name="check" :size="17" />{{ toast }}
      </div></Transition
    >
    <AppDialog
      v-if="settingsOpen"
      title="工作台设置"
      close-label="关闭设置"
      @close="settingsOpen = false"
    >
      <div class="settings-row">
        <div>
          <strong class="title-4">深色主题</strong>
          <p class="caption-5">为晚一点的灵感留一盏灯</p>
        </div>
        <button
          class="theme-switch"
          :class="{ checked: dark }"
          role="switch"
          :aria-checked="dark"
          aria-label="深色主题"
          @click="toggleTheme"
        >
          <span></span>
        </button>
      </div>
      <MemoryPanel />
      <button
        class="primary-button button-sm modal-done"
        @click="settingsOpen = false"
      >
        完成
      </button>
    </AppDialog>
  </div>
</template>
