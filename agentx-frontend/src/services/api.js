<<<<<<< HEAD
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api";

async function request(endpoint, options = {}) {
  const config = {
    method: "GET",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  };

  if (config.body && typeof config.body !== "string") {
    config.body = JSON.stringify(config.body);
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, config);
  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

function tryParseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return { message: text };
  }
}

export function scanEmails() {
  return request("/scan-emails", {
    method: "POST",
    body: {},
  });
}

export function runEmailAction(action, email) {
  return request("/scan-emails", {
    method: "POST",
    body: { action, email },
  });
}

export function summarizeMeeting(transcript) {
  return request("/summarize", {
    method: "POST",
    body: { transcript },
  });
}

export function generateResearch(topic) {
  return request("/research", {
    method: "POST",
    body: { topic },
  });
}

export function analyzeJournal(entry) {
  return request("/journal", {
    method: "POST",
    body: { entry },
  });
}

/** Send recorded audio blob to the backend for transcription */
export async function sendAudioForTranscription(audioBlob) {
  const formData = new FormData();
  formData.append("file", audioBlob, "recording.webm");

  const response = await fetch(`${API_BASE_URL}/transcribe`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

/** Send a small audio chunk for real-time streaming transcription */
export async function sendAudioChunk(audioBlob, chunkIndex) {
  const formData = new FormData();
  formData.append("file", audioBlob, `chunk_${chunkIndex}.webm`);

  const response = await fetch(`${API_BASE_URL}/transcribe`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

export function searchKnowledgeHub(query) {
  return request("/knowledge-hub", {
    method: "POST",
    body: { query },
  });
}

// ------------------------------------------------------------------
// Organization Knowledge Module API
// ------------------------------------------------------------------

/** Upload an organization document (PDF, DOCX, TXT). Replaces previous knowledge base. */
export async function uploadOrganizationDocument(file) {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${API_BASE_URL}/org-knowledge/upload`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Upload failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

/** Ask a question about the uploaded organization documents. */
export function askOrganizationQuestion(question) {
  return request("/org-knowledge/ask", {
    method: "POST",
    body: { question },
  });
}

/** Get the status of the organization knowledge base. */
export function getOrganizationKnowledgeStatus() {
  return request("/org-knowledge/status", {
    method: "GET",
  });
}

/** Clear the organization knowledge base. */
export function clearOrganizationKnowledge() {
  return request("/org-knowledge/clear", {
    method: "POST",
    body: {},
  });
}

// ------------------------------------------------------------------
// Action Agent — unified pending tasks + unread emails
// ------------------------------------------------------------------

export function getActionAgentDashboard() {
  return request("/action-agent", {
    method: "GET",
  });
}

// ------------------------------------------------------------------
// Task Management (Journal AI → Todo List)
// ------------------------------------------------------------------

export function getTasks() {
  return request("/tasks", {
    method: "GET",
  });
}

export function getTaskStats() {
  return request("/tasks/stats", {
    method: "GET",
  });
}

export function createTask(title) {
  return request("/tasks", {
    method: "POST",
    body: { title },
  });
}

export function updateTask(taskId, data) {
  return request(`/tasks/${taskId}`, {
    method: "PUT",
    body: data,
  });
}

export function deleteTask(taskId) {
  return request(`/tasks/${taskId}`, {
    method: "DELETE",
  });
}

export function runMeetingPipeline(transcript, useSample) {
  return request("/pipeline/run", {
    method: "POST",
    body: { transcript, use_sample: useSample },
  });
}

// ------------------------------------------------------------------
// Insight Agent — AI-generated insights from across data sources
// ------------------------------------------------------------------

export function getInsights() {
  return request("/insights", {
    method: "GET",
  });
}

export { API_BASE_URL };
=======
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api";

async function request(endpoint, options = {}) {
  const config = {
    method: "GET",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  };

  if (config.body && typeof config.body !== "string") {
    config.body = JSON.stringify(config.body);
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, config);
  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

function tryParseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return { message: text };
  }
}

export function scanEmails() {
  return request("/scan-emails", {
    method: "POST",
    body: {},
  });
}

export function runEmailAction(action, email) {
  return request("/scan-emails", {
    method: "POST",
    body: { action, email },
  });
}

export function summarizeMeeting(transcript) {
  return request("/summarize", {
    method: "POST",
    body: { transcript },
  });
}

export function generateResearch(topic) {
  return request("/research", {
    method: "POST",
    body: { topic },
  });
}

export function analyzeJournal(entry) {
  return request("/journal", {
    method: "POST",
    body: { entry },
  });
}

/** Send recorded audio blob to the backend for transcription */
export async function sendAudioForTranscription(audioBlob) {
  const formData = new FormData();
  formData.append("file", audioBlob, "recording.webm");

  const response = await fetch(`${API_BASE_URL}/transcribe`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

/** Send a small audio chunk for real-time streaming transcription */
export async function sendAudioChunk(audioBlob, chunkIndex) {
  const formData = new FormData();
  formData.append("file", audioBlob, `chunk_${chunkIndex}.webm`);

  const response = await fetch(`${API_BASE_URL}/transcribe`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Request failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

export function searchKnowledgeHub(query) {
  return request("/knowledge-hub", {
    method: "POST",
    body: { query },
  });
}

// ------------------------------------------------------------------
// Organization Knowledge Module API
// ------------------------------------------------------------------

/** Upload an organization document (PDF, DOCX, TXT). Replaces previous knowledge base. */
export async function uploadOrganizationDocument(file) {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${API_BASE_URL}/org-knowledge/upload`, {
    method: "POST",
    body: formData,
  });

  const text = await response.text();
  const data = text ? tryParseJson(text) : null;

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      data?.detail ||
      text ||
      `Upload failed: ${response.status}`;
    throw new Error(message);
  }

  return data;
}

/** Ask a question about the uploaded organization documents. */
export function askOrganizationQuestion(question) {
  return request("/org-knowledge/ask", {
    method: "POST",
    body: { question },
  });
}

/** Get the status of the organization knowledge base. */
export function getOrganizationKnowledgeStatus() {
  return request("/org-knowledge/status", {
    method: "GET",
  });
}

/** Clear the organization knowledge base. */
export function clearOrganizationKnowledge() {
  return request("/org-knowledge/clear", {
    method: "POST",
    body: {},
  });
}

// ------------------------------------------------------------------
// Action Agent — unified pending tasks + unread emails
// ------------------------------------------------------------------

export function getActionAgentDashboard() {
  return request("/action-agent", {
    method: "GET",
  });
}

// ------------------------------------------------------------------
// Task Management (Journal AI → Todo List)
// ------------------------------------------------------------------

export function getTasks() {
  return request("/tasks", {
    method: "GET",
  });
}

export function getTaskStats() {
  return request("/tasks/stats", {
    method: "GET",
  });
}

export function createTask(title) {
  return request("/tasks", {
    method: "POST",
    body: { title },
  });
}

export function updateTask(taskId, data) {
  return request(`/tasks/${taskId}`, {
    method: "PUT",
    body: data,
  });
}

export function deleteTask(taskId) {
  return request(`/tasks/${taskId}`, {
    method: "DELETE",
  });
}

export function runMeetingPipeline(transcript, useSample) {
  return request("/pipeline/run", {
    method: "POST",
    body: { transcript, use_sample: useSample },
  });
}

// ------------------------------------------------------------------
// Insight Agent — AI-generated insights from across data sources
// ------------------------------------------------------------------

export function getInsights() {
  return request("/insights", {
    method: "GET",
  });
}

// ------------------------------------------------------------------
// AI Chat (VAZ)
// ------------------------------------------------------------------

export function sendChatMessage(message, messages = []) {
  return request("/chat", {
    method: "POST",
    body: { message, messages },
  });
}

// ------------------------------------------------------------------
// VAZ Central Orchestrator (Shared by Dashboard VAZ & VAX Chat)
// ------------------------------------------------------------------

const VAZ_SESSION_STORAGE_KEY = "agentx-vaz-session-id";

export function getSharedVazSessionId() {
  let sid = localStorage.getItem(VAZ_SESSION_STORAGE_KEY);
  if (!sid) {
    sid =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `vaz-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    localStorage.setItem(VAZ_SESSION_STORAGE_KEY, sid);
  }
  return sid;
}

export function sendVazCommand(message, sessionId = getSharedVazSessionId()) {
  return request("/vaz/command", {
    method: "POST",
    body: { message, session_id: sessionId },
  });
}

export function confirmVazAction(sessionId, approved = true) {
  return request("/vaz/confirm", {
    method: "POST",
    body: { session_id: sessionId, approved },
  });
}

export function getVazSession(sessionId = getSharedVazSessionId()) {
  return request(`/vaz/session/${encodeURIComponent(sessionId)}`, {
    method: "GET",
  });
}

export { API_BASE_URL };
>>>>>>> 31ac2ad (retrieval)
