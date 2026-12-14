<script setup>
import {
  PhPlus,
  PhMagnifyingGlass,
  PhChat,
  PhNotePencil,
  PhCaretDoubleLeft,
  PhGearSix,
  PhMoon,
  PhSun,
  PhArrowUp,
  PhLightbulb,
  PhCode,
  PhCalendarBlank,
  PhSidebarSimple,
  PhX,
  PhCheck,
  PhCopy,
  PhStop,
  PhCaretDown,
  PhTrash,
  PhArrowCounterClockwise,
} from "@phosphor-icons/vue";

defineProps({ name: String, size: { type: Number, default: 20 } });
const icons = {
  plus: PhPlus,
  search: PhMagnifyingGlass,
  chat: PhChat,
  compose: PhNotePencil,
  collapse: PhCaretDoubleLeft,
  settings: PhGearSix,
  moon: PhMoon,
  sun: PhSun,
  send: PhArrowUp,
  idea: PhLightbulb,
  code: PhCode,
  calendar: PhCalendarBlank,
  sidebar: PhSidebarSimple,
  close: PhX,
  check: PhCheck,
  copy: PhCopy,
  stop: PhStop,
  down: PhCaretDown,
  trash: PhTrash,
  retry: PhArrowCounterClockwise,
};
</script>

<template>
  <component
    :is="icons[name] || icons.chat"
    :size="size"
    weight="regular"
    aria-hidden="true"
  />
</template>
