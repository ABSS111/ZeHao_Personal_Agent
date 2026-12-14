/** 供历史会话和记忆管理共用的本地 JSON 接口。 */
export async function api(path, method = "GET") {
  let response;
  try {
    // ① 沿用开发服务的 /api 代理，历史记录和记忆都由聊天接口自动写入。
    response = await fetch(`/api${path}`, { method });
  } catch {
    throw new Error("无法连接后端，请确认本地服务已启动");
  }
  // ② 删除成功无响应体；校验错误仅展示说明，避免回显原始输入。
  if (response.status === 204) return;
  const body = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const detail = body?.detail;
    const error = new Error(
      typeof detail === "string" ? detail : `请求失败（${response.status}），请稍后重试`,
    );
    error.status = response.status;
    throw error;
  }
  return body;
}
