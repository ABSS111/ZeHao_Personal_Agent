import test from "node:test";
import assert from "node:assert/strict";
import { effectScope, nextTick, ref } from "vue";
import { useContextWindow } from "../src/composables/useContextWindow.js";
import { streamBackendChat } from "../src/services/chat.js";

const usage = (used_tokens) => ({
  used_tokens,
  total_tokens: 65536,
  trigger_tokens: 52429,
});
const settle = () => new Promise((resolve) => setImmediate(resolve));

function setup(t, fetch) {
  // ① 隔离网络和响应式副作用，不修改真实会话。
  const original = globalThis.fetch;
  globalThis.fetch = fetch;
  const scope = effectScope();
  t.after(() => {
    scope.stop();
    globalThis.fetch = original;
  });
  const id = ref("a");
  const draft = ref("");
  const notices = [];
  const meter = scope.run(() =>
    useContextWindow(id, draft, (value) => notices.push(value)),
  );
  return { meter, id, draft, notices };
}

test("草稿预估不上传，切换会话不会被迟到的旧请求覆盖", async (t) => {
  let resolveFirst;
  const requests = [];
  const { meter, id, draft } = setup(t, (url) => {
    requests.push(url);
    if (requests.length === 1)
      return new Promise((resolve) => {
        resolveFirst = resolve;
      });
    return Response.json(usage(123));
  });
  id.value = "b";
  await nextTick();
  await settle();
  resolveFirst(Response.json(usage(999)));
  await settle();
  draft.value = "你好世界";
  assert.equal(meter.contextWindow.value.used_tokens, 126);
  assert.deepEqual(requests, [
    "/api/chat/context?thread_id=a",
    "/api/chat/context?thread_id=b",
  ]);
  draft.value = "";
  meter.appendText("hello");
  meter.resetPending();
  assert.equal(meter.contextWindow.value.used_tokens, 123);
});

test("流式压缩先显示进度，提交后使用摘要快照的占用量", async (t) => {
  // ② 模拟 SSE 的压缩事件，校验页面不会将压缩前的用量留在圆环中。
  const frames = [
    ["delta", { delta: "hello" }],
    ["compressing", { context: usage(53000) }],
    ["done", { context: usage(4100), compression: "compressed" }],
  ];
  const { meter, notices } = setup(t, (url) => {
    if (url !== "/api/chat") return Response.json(usage(52428));
    return new Response(
      frames
        .map(
          ([event, data]) =>
            `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`,
        )
        .join(""),
      { headers: { "Content-Type": "text/event-stream" } },
    );
  });
  await settle();
  const updates = [];
  for await (const frame of streamBackendChat("a", "hello")) {
    meter.handleFrame(frame);
    const current = meter.contextWindow.value;
    updates.push([current.used_tokens, current.compressing]);
  }
  assert.deepEqual(updates, [
    [52429, false],
    [53000, true],
    [4100, false],
  ]);
  assert.equal(notices.length, 1);
});
