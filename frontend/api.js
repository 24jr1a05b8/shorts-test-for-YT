const API_ROOT = "/api";

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      ...options,
      headers: {
        Accept: "application/json",
        ...options.headers,
      },
    });
  } catch {
    throw new Error("Could not reach ClipMiner. Check that the API server is running and try again.");
  }

  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : null;
  if (!response.ok) {
    const detail = body?.detail;
    const message =
      (typeof detail === "string" && detail) ||
      detail?.message ||
      body?.message ||
      `The request failed (${response.status}). Please try again.`;
    throw new Error(message);
  }
  return body;
}

function jsonOptions(method, payload) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

export const api = {
  listVideos: () => request("/videos"),
  uploadVideo: (file) => {
    const formData = new FormData();
    formData.append("file", file);
    return request("/videos/upload", { method: "POST", body: formData });
  },
  ingestYouTube: (url) =>
    request("/videos/youtube", jsonOptions("POST", { url, rights_confirmed: true })),
  listProjects: () => request("/creation/projects"),
  createProject: (topic, ageTarget) =>
    request("/creation/projects", jsonOptions("POST", { topic, age_target: ageTarget })),
  getProject: (projectId) => request(`/creation/projects/${encodeURIComponent(projectId)}`),
  generateStage: (projectId, stage) =>
    request(
      `/creation/projects/${encodeURIComponent(projectId)}/${stage}`,
      jsonOptions("POST", {}),
    ),
};
