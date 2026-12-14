<script setup>
import { computed, onBeforeUnmount, onMounted, ref, useId } from "vue";

const props = defineProps({ usage: { type: Object, required: true } });
const emit = defineEmits(["open", "retry"]);
const root = ref(null);
const tipId = useId();
const pinned = ref(false);
const hovered = ref(false);
const visible = computed(
  () => pinned.value || hovered.value || props.usage.compressing === true,
);
const format = new Intl.NumberFormat("zh-CN");

// ① 环形进度最大显示一圈，超过上限的草稿仍显示实际比例，避免误报剩余空间。
const percent = computed(() => {
  const { used_tokens, total_tokens } = props.usage;
  return total_tokens ? (used_tokens / total_tokens) * 100 : null;
});
const label = computed(() => {
  if (percent.value === null)
    return props.usage.unavailable ? "用量暂不可用" : "正在读取";
  if (props.usage.compressing) return "正在压缩上下文";
  if (percent.value > 0 && percent.value < 1)
    return percent.value < 0.01 ? "已用不足 0.01%" : `${percent.value.toFixed(2)}% 已用`;
  return `${Math.floor(percent.value)}% 已用`;
});
const threshold = computed(() =>
  Math.round((props.usage.trigger_tokens / props.usage.total_tokens) * 100),
);

function dismiss(event) {
  // ② 鼠标可悬停，触摸屏和键盘可固定提示。点外部或按 Esc 时关闭。
  if (event.key === "Escape" || !root.value?.contains(event.target)) {
    pinned.value = false;
    hovered.value = false;
  }
}
function toggle() {
  if (props.usage.unavailable) emit("retry");
  pinned.value = !pinned.value;
  hovered.value = false;
  if (pinned.value) emit("open");
}
onMounted(() => {
  document.addEventListener("pointerdown", dismiss);
  document.addEventListener("keydown", dismissKey);
});
function dismissKey(event) {
  if (event.key === "Escape") dismiss(event);
}
onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", dismiss);
  document.removeEventListener("keydown", dismissKey);
});
</script>

<template>
  <div
    ref="root"
    class="context-meter"
    @pointerenter="
      (event) => {
        if (event.pointerType === 'mouse') hovered = true;
      }
    "
    @pointerleave="hovered = false"
  >
    <button
      type="button"
      class="meter-button"
      :class="{
        busy: usage.compressing,
        near: usage.used_tokens >= usage.trigger_tokens,
      }"
      :aria-label="`上下文窗口，${label}`"
      :aria-expanded="visible"
      :aria-describedby="visible ? tipId : undefined"
      @click="toggle"
      @blur="pinned = false"
    >
      <svg viewBox="0 0 24 24" width="21" height="21" aria-hidden="true">
        <circle class="track" cx="12" cy="12" r="9" />
        <circle
          v-if="percent !== null"
          class="progress"
          cx="12"
          cy="12"
          r="9"
          pathLength="100"
          :stroke-dasharray="`${usage.compressing ? 68 : Math.min(100, percent)} 100`"
        />
      </svg>
    </button>
    <div v-if="visible" :id="tipId" class="meter-tip" role="tooltip">
      <span>上下文窗口</span>
      <strong>{{ label }}</strong>
      <small v-if="usage.unavailable">点击圆环重试</small>
      <template v-if="percent !== null">
        <span
          >约 {{ format.format(usage.used_tokens) }} /
          {{ format.format(usage.total_tokens) }} Token</span
        >
        <small v-if="!usage.compressing"
          >{{ usage.preview ? "含草稿或生成内容 · " : "" }}{{ threshold }}%
          自动压缩</small
        >
        <small v-if="usage.has_summary && !usage.compressing"
          >已包含历史摘要</small
        >
      </template>
    </div>
  </div>
</template>

<style scoped>
.context-meter {
  position: relative;
  flex: none;
  margin: 0 -6px;
}
.meter-button {
  display: grid;
  place-items: center;
  width: 30px;
  height: 34px;
  padding: 0;
  border-radius: 9px;
  color: #655f8b;
}
.dark .meter-button {
  color: #c1b8f3;
}
.meter-button:hover {
  background: var(--soft);
}
.meter-button svg {
  fill: none;
  stroke: currentColor;
  stroke-width: 3.4;
  transform: rotate(-90deg);
}
.track {
  opacity: 0.32;
}
.progress {
  transition: stroke-dasharray 0.32s ease;
}
.near .progress {
  stroke: #cf802a;
}
.busy svg {
  animation: spin 1.1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(270deg);
  }
}
.meter-tip {
  position: absolute;
  left: 50%;
  bottom: calc(100% + 10px);
  transform: translateX(-50%);
  display: grid;
  gap: 3px;
  text-align: center;
  color: white;
  background: #565276;
  width: 218px;
  padding: 12px 8px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.5;
  box-shadow: 0 7px 22px #24203c26;
  pointer-events: none;
  z-index: 6;
  font-variant-numeric: tabular-nums;
}
.meter-tip::after {
  content: "";
  position: absolute;
  top: 100%;
  left: 50%;
  transform: translateX(-50%);
  border: 6px solid transparent;
  border-top-color: #565276;
}
.meter-tip strong {
  font-size: 16px;
}
.meter-tip small {
  font-size: 12px;
  color: #ebe9ff;
}
@media (max-width: 600px) {
  .meter-tip {
    left: -74px;
    transform: none;
  }
  .meter-tip::after {
    left: 89px;
  }
}
</style>
