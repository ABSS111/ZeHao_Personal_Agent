<script setup>
import { onMounted, onBeforeUnmount, ref } from "vue";
import { api } from "../services/api";

const scopes = { project: "当前项目", global: "全局", agent: "当前智能体" };
const items = ref([]);
const query = ref("");
const page = ref(0);
const hasMore = ref(false);
const busy = ref(false);
const error = ref("");
const removing = ref(null);
let timer;
let closed = false;

async function refresh(index = 0, removeId = null) {
  if (busy.value) return;
  clearTimeout(timer);
  busy.value = true;
  error.value = "";
  try {
    // ① 遗忘指定的长期记忆，保留原始聊天记录，操作成功后再刷新列表。
    if (removeId) {
      await api(`/memory/${removeId}`, "DELETE");
      removing.value = null;
    }
    // ② 按关键词分页查询记忆正文，每页显示 5 条。
    const params = new URLSearchParams({ q: query.value, limit: 5, offset: index * 5 });
    const result = await api(`/memory?${params}`);
    items.value = result.items;
    page.value = index;
    hasMore.value = result.has_more;
    // ③ 后台仍在提取时自动更新，关闭设置后停止查询。
    if (!closed && result.pending) timer = setTimeout(() => refresh(index), 2500);
  } catch (reason) {
    error.value = reason.message;
  } finally {
    busy.value = false;
  }
}

onMounted(() => refresh());
onBeforeUnmount(() => {
  closed = true;
  clearTimeout(timer);
});
</script>

<template>
  <section class="memories body-6" aria-label="长期记忆">
    <strong class="title-4">长期记忆</strong>
    <p class="caption-5 hint">对话会自动保留上下文。稳定的偏好和项目约定会自动整理到这里，在新对话中继续使用。</p>
    <form v-if="items.length || query || error || page" class="line" @submit.prevent="refresh()">
      <input v-model="query" type="search" aria-label="搜索记忆" placeholder="搜索记忆" @search="refresh()" />
      <button class="secondary-button button-sm" :disabled="busy">{{ error ? '重试' : '搜索' }}</button>
    </form>
    <p v-if="!items.length && !error" class="hint caption-5">
      {{ busy ? '正在读取…' : query ? '没有匹配的记忆' : '暂时没有长期记忆' }}
    </p>
    <article v-for="item in items" :key="item.id">
      <p>{{ item.content }}</p>
      <div class="line caption-5">
        <span>{{ scopes[item.scope] }}</span>
        <template v-if="removing === item.id">
          <button :disabled="busy" @click="removing = null">取消</button>
          <button class="remove" :disabled="busy" @click="refresh(0, item.id)">确认忘记</button>
        </template>
        <button v-else :disabled="busy" @click="removing = item.id">忘记</button>
      </div>
    </article>
    <div v-if="page || hasMore" class="line">
      <button :disabled="busy || !page" @click="refresh(page - 1)">上一页</button>
      <button :disabled="busy || !hasMore" @click="refresh(page + 1)">下一页</button>
    </div>
    <p v-if="error" role="alert" class="remove">{{ error }}</p>
  </section>
</template>

<style scoped>
.memories, article { border-top: 1px solid var(--border); padding-top: 12px; }
.memories { margin-bottom: 18px; }
.line { display: flex; gap: 12px; align-items: center; margin: 10px 0; }
.line > :first-child { margin-right: auto; }
article { overflow-wrap: anywhere; }
article .line, .hint { color: var(--muted); }
.hint { margin: 6px 0 14px; line-height: 1.7; }
input {
  flex: 1; min-width: 0; background: var(--canvas); color: var(--text); font: inherit;
  border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px;
}
article button:hover { color: var(--accent); }
.remove { color: var(--error); }
button:disabled { opacity: .55; cursor: default; }
</style>
