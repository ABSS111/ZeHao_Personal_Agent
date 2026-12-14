import test from "node:test";
import assert from "node:assert/strict";
import { readSSE, streamBackendChat } from "../src/services/chat.js";

test("SSE supports UTF-8 characters and CRLF split across arbitrary network chunks", async () => {
  const text =
    'event: delta\r\ndata: {"delta":"你好\\n世界"}\r\n\r\nevent: done\ndata: {"finished_reason":"completed"}\n\n';
  const bytes = new TextEncoder().encode(text);
  const body = new ReadableStream({
    start(controller) {
      // ① 逐字节拆分，覆盖汉字和 SSE 帧边界跨网络包的情况。
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  const frames = [];
  for await (const frame of readSSE(body)) frames.push(frame);
  assert.deepEqual(frames, [
    { event: "delta", data: { delta: "你好\n世界" } },
    { event: "done", data: { finished_reason: "completed" } },
  ]);
});

test("backend SSE errors are surfaced instead of being treated as success", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response('event: error\ndata: {"message":"智能体暂时不可用"}\n\n', {
      headers: { "Content-Type": "text/event-stream" },
    });
  try {
    await assert.rejects(async () => {
      for await (const _ of streamBackendChat(
        "test-thread",
        "hello",
        new AbortController().signal,
      )) {
        /* ① 消费完整流，确保流内错误向调用方传递。 */
      }
    }, /智能体暂时不可用/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("backend connection without done event is reported as incomplete", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response('event: delta\ndata: {"delta":"部分内容"}\n\n', {
      headers: { "Content-Type": "text/event-stream" },
    });
  try {
    await assert.rejects(async () => {
      for await (const _ of streamBackendChat(
        "test-thread",
        "hello",
        new AbortController().signal,
      )) {
        /* ① 连接结束仍需收到协议约定的 done 帧。 */
      }
    }, /提前结束/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("malformed SSE text produces a readable protocol error", async () => {
  const body = new Response("event: delta\ndata: not-json\n\n").body;
  await assert.rejects(async () => {
    for await (const _ of readSSE(body)) {
      /* ① 不把无法解析的数据当作正常模型文本。 */
    }
  }, /无法解析/);
});

test("network failure is explained without replacing cancellation errors", async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () => {
      throw new TypeError("Failed to fetch");
    };
    await assert.rejects(async () => {
      for await (const _ of streamBackendChat(
        "test-thread",
        "hello",
        new AbortController().signal,
      )) {
      }
    }, /无法连接后端/);
    const controller = new AbortController();
    controller.abort();
    globalThis.fetch = async () => {
      throw new DOMException("aborted", "AbortError");
    };
    await assert.rejects(
      async () => {
        for await (const _ of streamBackendChat(
          "test-thread",
          "hello",
          controller.signal,
        )) {
        }
      },
      { name: "AbortError" },
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
