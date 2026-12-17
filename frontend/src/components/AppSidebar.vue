<script setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import AppIcon from "./AppIcon.vue";
import BrandMark from "./BrandMark.vue";
import AppDialog from "./AppDialog.vue";

const props = defineProps({
  threads: Array,
  activeId: String,
  open: Boolean,
  collapsed: Boolean,
  blocked: Boolean,
  deleteThread: { type: Function, required: true },
});
const emit = defineEmits(["new", "new-group", "select", "close", "settings", "collapse"]);
const query = ref("");
const pendingDelete = ref(null);
const deleting = ref(false);
const deleteError = ref("");

function cancelDelete() {
  if (deleting.value) return;
  pendingDelete.value = null;
  deleteError.value = "";
}

async function confirmDelete() {
  // ① 等待后端确认，阻止重复提交。失败时保留原会话和弹窗，方便用户重试。
  if (!pendingDelete.value || deleting.value) return;
  deleting.value = true;
  deleteError.value = "";
  try {
    await props.deleteThread(pendingDelete.value.id);
    pendingDelete.value = null;
  } catch (error) {
    deleteError.value = error.message || "删除失败，请稍后重试";
  } finally {
    deleting.value = false;
  }
}

const sidebar = ref(null);
const mobile = ref(false);
let media;
let previousFocus;
const updateViewport = () => {
  mobile.value = media.matches;
  // ① 切回宽屏时解除抽屉对工作区的锁定，桌面折叠状态独立保留。
  if (!mobile.value && props.open) emit("close");
};
onMounted(() => {
  // ① 移动端隐藏侧栏不可获得焦点，桌面侧栏保持正常键盘访问。
  media = window.matchMedia("(max-width: 900px)");
  updateViewport();
  media.addEventListener("change", updateViewport);
});
onBeforeUnmount(() => media?.removeEventListener("change", updateViewport));
watch(
  () => props.open,
  async (open) => {
    if (!mobile.value) return;
    if (open) {
      previousFocus = document.activeElement;
      await nextTick();
      sidebar.value?.querySelector(".mobile-close")?.focus();
    } else {
      await nextTick();
      if (previousFocus?.isConnected) previousFocus.focus();
    }
  },
);
const groups = computed(() => {
  // ② 搜索仅筛选本地会话，保留原始记录，清空关键词即可恢复列表。
  const filtered = props.threads
    .filter((thread) =>
      thread.title.toLowerCase().includes(query.value.toLowerCase()),
    )
    .sort((first, second) => second.updatedAt - first.updatedAt);
  const today = new Date().toDateString();
  return [
    {
      label: "今天",
      items: filtered.filter(
        (thread) => new Date(thread.updatedAt).toDateString() === today,
      ),
    },
    {
      label: "更早的对话",
      items: filtered.filter(
        (thread) => new Date(thread.updatedAt).toDateString() !== today,
      ),
    },
  ].filter((group) => group.items.length);
});

watch(
  () => props.activeId,
  async () => {
    // ① 更新前读取胶囊的实时位置和高度，快速连点时从上一段动画的中途接续。
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const currentPill = () => sidebar.value?.querySelector(".selection-pill");
    const from = currentPill()?.getBoundingClientRect();
    if (!from?.height) return;

    // ② 胶囊随选中行一起排版，搜索、分组和滚动无需额外维护坐标。
    await nextTick();
    const pill = currentPill();
    if (!pill?.animate) return;
    const to = pill.getBoundingClientRect();
    if (!to.height) return;
    const offset = from.top - to.top + (from.height - to.height) / 2;
    if (Math.abs(offset) < 1) return;

    // ③ 仅沿纵向拉长底色，越过目标后压缩、回弹，文字和图标保持静止。
    const stretch = Math.min(0.62, (Math.abs(offset) / to.height) * 0.36);
    const bounce = -Math.sign(offset) * 3;
    const pose = (y, scale) => `translateY(${y}px) scaleY(${scale})`;
    pill.animate(
      [
        { transform: pose(offset, from.height / to.height), easing: "ease-in" },
        {
          transform: pose(offset * 0.62, 1 + stretch),
          offset: 0.28,
          easing: "ease-out",
        },
        { transform: pose(bounce, 0.91), offset: 0.64, easing: "ease-in-out" },
        {
          transform: pose(-bounce * 0.32, 1.035),
          offset: 0.82,
          easing: "ease-out",
        },
        { transform: "none" },
      ],
      { duration: 420 + Math.min(120, Math.abs(offset) * 0.45) },
    );
  },
);

function select(id) {
  emit("select", id);
  emit("close");
}
function trapDrawerFocus(event) {
  if (!mobile.value || !props.open || event.key !== "Tab") return;
  // ③ 抽屉打开时键盘焦点留在侧栏内，避免跳入后方被遮挡的内容。
  const elements = [...sidebar.value.querySelectorAll("button, input")].filter(
    (element) => !element.disabled && element.getClientRects().length,
  );
  const first = elements[0];
  const last = elements.at(-1);
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
</script>

<template>
  <button
    v-if="open"
    class="sidebar-backdrop"
    aria-label="关闭会话列表"
    @click="emit('close')"
  ></button>
  <aside
    ref="sidebar"
    class="sidebar"
    :class="{ 'is-open': open, collapsed }"
    :inert="blocked || (mobile && !open)"
    aria-label="会话列表"
    @keydown="trapDrawerFocus"
  >
    <div class="brand">
      <BrandMark />
      <span class="brand-name">ZeHao</span>
      <button
        class="icon-button desktop-toggle"
        aria-label="收起侧栏"
        @click="emit('collapse')"
      >
        <AppIcon name="collapse" :size="17" />
      </button>
      <button
        class="icon-button mobile-close"
        aria-label="关闭侧栏"
        @click="emit('close')"
      >
        <AppIcon name="close" />
      </button>
    </div>
    <button
      class="new-chat button-sm"
      @click="
        emit('new');
        emit('close');
      "
    >
      <AppIcon name="plus" />新对话
    </button>
    <button class="new-chat group-new-chat button-sm" @click="emit('new-group')">
      <AppIcon name="chat" />新群聊
    </button>
    <label class="search-field"
      ><AppIcon name="search" :size="18" /><input
        v-model="query"
        aria-label="搜索对话"
        placeholder="搜索对话"
    /></label>
    <nav class="conversation-list" aria-label="历史对话">
      <div
        v-for="group in groups"
        :key="group.label"
        class="conversation-group"
      >
        <p class="caption-4 group-label">{{ group.label }}</p>
        <div
          v-for="thread in group.items"
          :key="thread.id"
          class="conversation-row"
          :class="{ selected: thread.id === activeId }"
        >
          <span
            v-if="thread.id === activeId"
            class="selection-pill"
            aria-hidden="true"
          ></span>
          <button
            class="conversation-select body-5"
            :aria-label="thread.mode === 'group' ? `群聊：${thread.title}` : undefined"
            :aria-current="thread.id === activeId ? 'page' : undefined"
            @click="select(thread.id)"
          >
            <!-- ① 左侧图标区分单聊和群聊，把可用宽度留给会话标题。 -->
            <AppIcon
              :name="thread.mode === 'group' ? 'group' : 'chat'"
              :size="19"
            />
            <span>{{ thread.title }}</span>
          </button>
          <button
            class="delete-conversation icon-button"
            :aria-label="`删除会话：${thread.title}`"
            @click="pendingDelete = thread"
          >
            <AppIcon name="trash" :size="15" />
          </button>
        </div>
      </div>
      <p v-if="!groups.length" class="search-empty body-6">
        没有找到相关对话<br />试试其他关键词
      </p>
    </nav>
    <div class="sidebar-bottom">
      <span class="profile-avatar">Z</span>
      <div class="profile-copy">
        <strong class="title-4">文泽豪</strong>
      </div>
      <button
        class="icon-button"
        aria-label="打开工作台设置"
        @click="emit('settings')"
      >
        <AppIcon name="settings" />
      </button>
    </div>
  </aside>
  <AppDialog
    v-if="pendingDelete"
    title="删除这段对话？"
    close-label="关闭删除确认"
    @close="cancelDelete"
  >
    <p class="body-6 modal-copy">
      将删除「{{
        pendingDelete.title
      }}」的聊天记录和会话上下文。已保存的长期记忆会保留，可在设置中单独删除。
    </p>
    <p v-if="deleteError" class="body-6 delete-error" role="alert">
      {{ deleteError }}
    </p>
    <div class="modal-actions" :aria-busy="deleting">
      <button
        class="secondary-button button-sm"
        :disabled="deleting"
        @click="cancelDelete"
      >
        保留对话
      </button>
      <button
        class="danger-button button-sm"
        :disabled="deleting"
        @click="confirmDelete"
      >
        {{ deleting ? "正在删除…" : "确认删除" }}
      </button>
    </div>
  </AppDialog>
</template>

<style scoped>
.delete-error {
  color: var(--error);
  margin-bottom: 16px;
}
.modal-actions button:disabled {
  opacity: 0.6;
}
</style>
