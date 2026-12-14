<script setup>
import { nextTick, onMounted, onUnmounted, ref, useId } from "vue";
import AppIcon from "./AppIcon.vue";

defineProps({
  title: String,
  closeLabel: { type: String, default: "关闭弹窗" },
});
const emit = defineEmits(["close"]);
const dialog = ref(null);
const titleId = useId();
let previousFocus;
const focusable = () =>
  [
    ...dialog.value.querySelectorAll(
      'button:not(:disabled), select, input, textarea, a[href], [tabindex="0"]',
    ),
  ].filter((element) => !element.hidden);

onMounted(async () => {
  // ① 打开弹窗时移入焦点，关闭后返回原操作按钮，键盘用户无需重新寻找位置。
  previousFocus = document.activeElement;
  await nextTick();
  (
    dialog.value.querySelector("[autofocus]") ||
    focusable()[0] ||
    dialog.value
  ).focus();
});
onUnmounted(async () => {
  await nextTick();
  if (previousFocus?.isConnected) previousFocus.focus();
  else document.querySelector("#chat-input")?.focus();
});

function handleKeydown(event) {
  // ② Tab 限定在弹窗内部；Escape 只关闭当前弹窗，不误操作后面的侧栏。
  if (event.key === "Escape") {
    event.preventDefault();
    emit("close");
    return;
  }
  if (event.key !== "Tab") return;
  const elements = focusable();
  const first = elements[0];
  const last = elements.at(-1);
  if (!first) {
    event.preventDefault();
    return;
  }
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  }
  if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
</script>

<template>
  <div
    class="modal-backdrop"
    @click.self="emit('close')"
    @keydown.stop="handleKeydown"
  >
    <section
      ref="dialog"
      class="settings-modal"
      role="dialog"
      aria-modal="true"
      :aria-labelledby="titleId"
      tabindex="-1"
    >
      <div class="modal-heading">
        <h2 :id="titleId" class="heading-6">{{ title }}</h2>
        <button
          class="icon-button"
          :aria-label="closeLabel"
          @click="emit('close')"
        >
          <AppIcon name="close" />
        </button>
      </div>
      <slot></slot>
    </section>
  </div>
</template>
