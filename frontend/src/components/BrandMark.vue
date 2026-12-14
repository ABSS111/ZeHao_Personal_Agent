<script setup>
defineProps({ small: Boolean });
</script>

<template>
  <span class="brand-mark" :class="{ small }" aria-hidden="true" />
</template>
