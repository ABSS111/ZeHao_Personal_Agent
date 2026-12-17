import test from "node:test";
import assert from "node:assert/strict";
import {
  loadWorkspace,
  saveWorkspace,
  WORKSPACE_KEY,
} from "../src/services/workspaceStorage.js";

const firstId = "7d39da6e-8b6c-4f22-aead-158b18d0349f";
const secondId = "c230d4c9-08bd-4135-b26c-ea34ef1fb24b";
const thread = (id = firstId) => ({
  id,
  title: "测试会话",
  messages: [],
  draft: "未发送草稿",
  updatedAt: 100,
});
const storageWith = (entries) => ({ getItem: (key) => entries[key] ?? null });

test("workspace restores conversation and drafts without restoring obsolete mode", () => {
  const result = loadWorkspace(
    storageWith({
      [WORKSPACE_KEY]: JSON.stringify({
        threads: [thread(), { ...thread(secondId), draft: "另一份草稿" }],
        activeId: secondId,
        mode: "demo",
      }),
    }),
    [thread()],
  );
  assert.equal(result.activeId, secondId);
  assert.equal(Object.hasOwn(result, "mode"), false);
  assert.deepEqual(
    result.threads.map((entry) => entry.draft),
    ["未发送草稿", "另一份草稿"],
  );
});

test("legacy local history is preserved without mislabelling it as backend output", () => {
  const entry = {
    ...thread(),
    messages: [
      {
        role: "assistant",
        content: "部分回复",
        status: "streaming",
        mode: "demo",
      },
    ],
  };
  const result = loadWorkspace(
    storageWith({ "zehao.chat.demo.v1": JSON.stringify([entry]) }),
    [thread()],
  );
  assert.equal(result.threads[0].messages[0].status, "stopped");
  assert.equal(result.threads[0].messages[0].content, "部分回复");
  assert.equal(result.threads[0].messages[0].source, "local");
  assert.equal(Object.hasOwn(result.threads[0].messages[0], "mode"), false);
});

test("restores the single-chat web switch and the original turn's retry flag", () => {
  const single = {
    ...thread(),
    webSearch: true,
    messages: [{ role: "user", content: "总结网页", webSearch: true }],
  };
  const group = { ...thread(secondId), mode: "group", webSearch: true };
  const { threads } = loadWorkspace(
    storageWith({ [WORKSPACE_KEY]: JSON.stringify({ threads: [single, group] }) }),
    [thread()],
  );
  assert.equal(threads[0].webSearch, true);
  assert.equal(threads[0].messages[0].webSearch, true);
  assert.equal(threads[1].webSearch, false);
});

test("one damaged record does not discard other valid conversation records", () => {
  const result = loadWorkspace(
    storageWith({
      [WORKSPACE_KEY]: JSON.stringify({
        threads: [null, { id: "invalid" }, thread()],
        activeId: "invalid",
      }),
    }),
    [thread(secondId)],
  );
  assert.equal(result.threads.length, 1);
  assert.equal(result.activeId, firstId);
});

test("corrupt or unavailable browser storage falls back safely", () => {
  assert.equal(
    loadWorkspace(storageWith({ [WORKSPACE_KEY]: "{" }), [thread()]).activeId,
    firstId,
  );
  assert.equal(loadWorkspace(null, [thread()]).activeId, firstId);
  assert.equal(
    saveWorkspace(
      {
        setItem() {
          throw new Error("quota exceeded");
        },
      },
      {},
    ),
    false,
  );
});
