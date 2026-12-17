import { normalizeSources } from "./webSources.js";

/** 将任意网络分片还原为完整 SSE 帧，避免半个汉字或半个事件被提前解析。 */
export async function* readSSE(body) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    // ① UTF-8 流式解码可跨网络分片保留汉字；空行才代表一帧结束。
    while (true) {
      const { value, done } = await reader.read();
      buffer += done
        ? decoder.decode()
        : decoder.decode(value, { stream: true });
      let separator;
      while ((separator = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, separator.index);
        buffer = buffer.slice(separator.index + separator[0].length);
        let event = "message";
        const data = [];
        for (const line of frame.split(/\r?\n/)) {
          if (line.startsWith("event:")) event = line.slice(6).trim();
          if (line.startsWith("data:"))
            data.push(line.slice(5).replace(/^ /, ""));
        }
        // ② 忽略心跳注释，不把心跳误当作用户可见的消息。
        if (data.length) {
          let parsed;
          try {
            parsed = JSON.parse(data.join("\n"));
          } catch {
            throw new Error("收到无法解析的回复，请重新尝试");
          }
          yield { event, data: parsed };
        }
      }
      if (done) break;
    }
  } finally {
    // ③ 停止生成、异常或正常结束后释放读取器，终止不再使用的响应流。
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

/** 发送当前轮次的用户消息，通过 SSE 逐段接收智能体回复。 */
export async function* streamBackendChat(threadId, message, signal, turnId, options = {}) {
  // ① 采用 POST fetch 读取 SSE，以匹配后端的 JSON 请求体。
  let response;
  try {
    response = await fetch("/api/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify({ thread_id: threadId, message, turn_id: turnId, ...options }),
      signal,
    });
  } catch (error) {
    // ② 取消请求继续传播，真正的连接失败用可操作的中文提示呈现。
    if (signal?.aborted || error.name === "AbortError") throw error;
    throw new Error("无法连接后端，请确认本地后端服务已启动");
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(
      typeof error?.detail === "string"
        ? error.detail
        : response.status === 422
          ? "请求参数校验失败，请刷新页面后重试"
          : `后端服务暂时不可用（${response.status}），请确认服务已启动`,
    );
  }
  if (
    !response.body ||
    !response.headers.get("content-type")?.includes("text/event-stream")
  ) {
    throw new Error("后端未返回 SSE 事件流，请检查服务地址");
  }
  // ③ 校验数据结构；区分正常终止和流内错误，连接结束不代表模型一定成功完成。
  for await (const frame of readSSE(response.body)) {
    if (
      !frame.data ||
      typeof frame.data !== "object" ||
      Array.isArray(frame.data)
    )
      throw new Error("回复数据格式异常，请重新尝试");
    if (frame.event === "error")
      throw new Error(frame.data.message || "智能体调用失败，请稍后重试");
    if (["delta", "member_delta"].includes(frame.event) && typeof frame.data.delta !== "string")
      throw new Error("回复文本格式异常，请重新尝试");
    if (["member_start", "member_delta"].includes(frame.event) &&
      ["id", "speaker", "name"].some((key) => typeof frame.data[key] !== "string" || !frame.data[key]))
      throw new Error("群聊发言标识缺失，请重新尝试");
    if (frame.event === "member" &&
      (typeof frame.data.speech?.id !== "string" || typeof frame.data.speech.content !== "string"))
      throw new Error("群聊发言格式异常，请重新尝试");
    if (frame.event === "done" && Object.hasOwn(frame.data, "sources"))
      frame.data.sources = normalizeSources(frame.data.sources);
    if (["start", "delta", "member_start", "member_delta", "member", "group_notice", "compressing", "done"].includes(frame.event))
      yield frame;
    if (frame.event === "done") return;
  }
  throw new Error("回复连接提前结束，你可以重新尝试");
}
