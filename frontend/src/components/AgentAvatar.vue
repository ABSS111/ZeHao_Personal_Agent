<script setup>
import { computed } from "vue";

const props = defineProps({
  member: String,
  name: String,
});

const portraits = {
  leader: "0 0",
  research: "100% 0",
  analysis: "0 100%",
  writer: "100% 100%",
};
const position = computed(() => Object.hasOwn(portraits, props.member) ? portraits[props.member] : "");
</script>

<template>
  <span
    class="agent-avatar"
    :class="{ 'agent-portrait': position }"
    :style="position ? { backgroundPosition: position } : undefined"
    aria-hidden="true"
  >{{ position ? "" : name?.slice(0, 1) }}</span>
</template>

<style scoped>
.agent-avatar {
  display: inline-grid;
  flex: none;
  width: 24px;
  height: 24px;
  place-items: center;
  border: 1px solid var(--surface);
  border-radius: 50%;
  background: var(--selected);
  color: var(--text);
  box-shadow: 0 0 0 1px var(--border);
  font-size: 11px;
  font-weight: 650;
}

.agent-portrait {
  background-image: url("../assets/agent-avatars.png");
  background-repeat: no-repeat;
  background-size: 200% 200%;
}
</style>
