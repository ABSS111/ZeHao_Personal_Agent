<script setup>
import { nextTick, ref, watch } from "vue";
import AppIcon from "./AppIcon.vue";

const props = defineProps({
  message: Object,
  modal: Boolean,
});
const emit = defineEmits(["close"]);
const panel = ref(null);
const closeButton = ref(null);
const list = ref(null);

watch([() => props.message?.turnId || props.message?.id, () => props.modal], async () => {
  if (!props.message) return;
  // ① 换一条回复时从该回复的第一条来源开始阅读。
  await nextTick();
  if (list.value) list.value.scrollTop = 0;
  closeButton.value?.focus({ preventScroll: true });
});

function keepFocusInDrawer(event) {
  if (!props.modal) return;
  // ② 移动端在关闭按钮和网页链接之间循环聚焦，桌面可直接返回聊天区。
  const items = panel.value.querySelectorAll("button, a[href]");
  const first = items[0];
  const last = items[items.length - 1];
  if ((event.shiftKey && document.activeElement === first)
      || (!event.shiftKey && document.activeElement === last)) {
    event.preventDefault();
    (event.shiftKey ? last : first)?.focus();
  }
}
</script>

<template>
  <Transition name="source-slide">
    <div
      v-if="message"
      class="source-drawer"
      :class="{ 'source-drawer-modal': modal }"
      @click.self="modal && emit('close')"
    >
      <section
        id="web-sources-panel"
        ref="panel"
        class="source-panel"
        :role="modal ? 'dialog' : 'complementary'"
        :aria-modal="modal ? 'true' : undefined"
        aria-labelledby="web-sources-title"
        @keydown.tab="keepFocusInDrawer"
      >
        <header class="source-header">
          <div class="source-heading">
            <span class="source-heading-icon"><AppIcon name="link" :size="18" /></span>
            <h2 id="web-sources-title" class="title-3">网页来源</h2>
          </div>
          <button
            ref="closeButton"
            type="button"
            class="icon-button"
            aria-label="关闭网页来源"
            @click="emit('close')"
          >
            <AppIcon name="close" :size="19" />
          </button>
        </header>
        <ul ref="list" class="source-list">
          <li v-for="source in message.sources" :key="source.url">
            <a class="source-card" :href="source.url" target="_blank" rel="noopener noreferrer">
              <div class="source-meta caption-5">
                <AppIcon name="link" :size="13" />
                <span class="source-domain">{{ source.domain }}</span>
                <time v-if="source.published_at" :datetime="source.published_at">{{ source.published_at }}</time>
                <span v-if="source.status === 'extracted'" class="source-read">已读取正文</span>
              </div>
              <div class="source-title">
                <h3 class="title-4">{{ source.title || source.domain }}</h3>
                <AppIcon name="external" :size="15" />
              </div>
              <p v-if="source.snippet" class="source-snippet body-6">{{ source.snippet }}</p>
            </a>
          </li>
        </ul>
      </section>
    </div>
  </Transition>
</template>

<style scoped>
.source-drawer {
  --source-width: clamp(310px, 28vw, 386px);
  position: relative;
  flex: none;
  width: var(--source-width);
  overflow: hidden;
}

.source-panel {
  position: absolute;
  inset: 0 0 0 auto;
  display: flex;
  flex-direction: column;
  width: var(--source-width);
  border-left: 1px solid var(--border);
  background: var(--canvas);
}

.source-header,
.source-heading,
.source-meta,
.source-title {
  display: flex;
  align-items: center;
}

.source-header {
  flex: none;
  min-height: 70px;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
  background: color-mix(in srgb, var(--soft) 65%, var(--canvas));
}

.source-heading {
  gap: 10px;
}

.source-heading-icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: var(--surface);
  color: var(--muted);
}

.source-list {
  flex: 1;
  min-height: 0;
  margin: 0;
  padding: 12px 12px 20px;
  overflow-y: auto;
  overscroll-behavior: contain;
  list-style: none;
}

.source-list li + li {
  margin-top: 7px;
}

.source-card {
  display: block;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--surface);
  text-decoration: none;
}

.source-card:hover {
  border-color: var(--line);
  background: var(--soft);
}

.source-meta {
  flex-wrap: wrap;
  gap: 4px 7px;
  color: var(--muted);
}

.source-domain,
.source-title h3 {
  overflow-wrap: anywhere;
}

.source-read {
  padding: 1px 6px;
  border-radius: 7px;
  background: var(--selected);
  color: var(--text);
}

.source-title {
  justify-content: space-between;
  gap: 7px;
  margin-top: 6px;
}

.source-title svg {
  color: var(--muted);
}

.source-snippet {
  display: -webkit-box;
  margin-top: 5px;
  overflow: hidden;
  color: var(--muted);
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

/* ③ 桌面宽度与面板位置同步过渡，移动端在遮罩上方从右侧滑入。 */
.source-slide-enter-active,
.source-slide-leave-active {
  transition: width 260ms cubic-bezier(0.22, 1, 0.36, 1), background-color 260ms ease;
}

.source-slide-enter-active .source-panel,
.source-slide-leave-active .source-panel {
  transition: transform 260ms cubic-bezier(0.22, 1, 0.36, 1);
}

.source-slide-enter-from:not(.source-drawer-modal),
.source-slide-leave-to:not(.source-drawer-modal) {
  width: 0;
}

.source-slide-enter-from .source-panel,
.source-slide-leave-to .source-panel {
  transform: translateX(100%);
}

.source-drawer-modal {
  --source-width: min(100vw - 20px, 400px);
  position: fixed;
  z-index: 61;
  inset: 0;
  width: auto;
  background: #14141a63;
}

.source-drawer-modal.source-slide-enter-from,
.source-drawer-modal.source-slide-leave-to {
  background-color: transparent;
}

.source-drawer-modal .source-header {
  padding-top: max(12px, env(safe-area-inset-top));
}

@media (prefers-reduced-motion: reduce) {
  .source-drawer,
  .source-panel {
    transition: none !important;
  }
}
</style>
