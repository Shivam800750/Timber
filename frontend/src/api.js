async function call(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    credentials: "same-origin",
    headers: options.body ? { "Content-Type": "application/json" } : undefined,
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    const msg = Array.isArray(d) ? d.map((e) => e.msg.replace(/^Value error, /, "")).join(". ") : d || "Something went wrong";
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return data;
}

async function upload(path, form) {
  const res = await fetch(`/api${path}`, { method: "POST", body: form, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The upload failed. Please try again.");
  return data;
}

export const api = {
  uploadDocument: (kind, file) => { const f = new FormData(); f.append("kind", kind); f.append("file", file); return upload("/documents", f); },
  deleteDocument: (id) => call(`/documents/${id}`, { method: "DELETE" }),
  forgot: (email) => call("/auth/forgot", { method: "POST", body: { email } }),
  resetPassword: (token, password) => call("/auth/reset", { method: "POST", body: { token, password } }),
  evaluateDocuments: () => call("/audit/evaluate-documents", { method: "POST" }),
  monitoring: (days) => call(`/monitoring?days=${days}`),
  policies: () => call("/policies"),
  policy: (id) => call(`/policies/${id}`),
  uploadPolicy: (fields, file) => { const f = new FormData(); Object.entries(fields).forEach(([k, v]) => f.append(k, v)); f.append("file", file); return upload("/policies", f); },
  publishPolicy: (id) => call(`/policies/${id}/publish`, { method: "POST" }),
  retirePolicy: (id) => call(`/policies/${id}/retire`, { method: "POST" }),
  deletePolicy: (id) => call(`/policies/${id}`, { method: "DELETE" }),
  me: () => call("/auth/me"),
  providers: () => call("/auth/providers"),
  login: (body) => call("/auth/login", { method: "POST", body }),
  register: (body) => call("/auth/register", { method: "POST", body }),
  logout: () => call("/auth/logout", { method: "POST" }),
  applications: () => call("/applications"),
  application: (id) => call(`/applications/${id}`),
  apply: (body) => call("/applications", { method: "POST", body }),
  chat: (question, lang) => call("/chat", { method: "POST", body: lang ? { question, lang } : { question } }),
  explainHindi: (id) => call(`/applications/${id}/explain?lang=hi`),
  grievances: () => call("/grievances"),
  grievance: (body) => call("/grievances", { method: "POST", body }),
  auditStats: () => call("/audit/stats"),
  auditChats: () => call("/audit/chats?limit=30"),
  auditEvents: () => call("/audit/events?limit=40"),
  runTests: () => call("/audit/run-tests", { method: "POST" }),
  modelCard: () => call("/model/card"),
  retrieval: () => call("/audit/retrieval"),
  evaluate: () => call("/audit/evaluate", { method: "POST" }),
  requestReview: (id) => call(`/applications/${id}/request-review`, { method: "POST" }),
  reviewQueue: () => call("/reviews/queue"),
  reviewStats: () => call("/reviews/stats"),
  reviewHistory: () => call("/reviews/history"),
  reviewCase: (id) => call(`/reviews/${id}`),
  claimReview: (id) => call(`/reviews/${id}/claim`, { method: "POST" }),
  releaseReview: (id) => call(`/reviews/${id}/release`, { method: "POST" }),
  decideReview: (id, action, note) => call(`/reviews/${id}/decide`, { method: "POST", body: { action, note } }),
  fraudStats: () => call("/fraud/stats"),
  fraudAlerts: (status = "active") => call(`/fraud/alerts?status=${status}`),
  fraudAlert: (id) => call(`/fraud/alerts/${id}`),
  fraudClaim: (id) => call(`/fraud/alerts/${id}/claim`, { method: "POST" }),
  fraudAct: (id, action, note) => call(`/fraud/alerts/${id}/act`, { method: "POST", body: { action, note } }),
  fraudScan: () => call("/fraud/scan", { method: "POST" }),
  fraudEvaluate: () => call("/fraud/evaluate", { method: "POST" }),
  privacy: () => call("/privacy"),
  setConsent: (purpose, granted) => call(`/privacy/consents/${purpose}`, { method: "PUT", body: { granted } }),
  setNominee: (n) => call("/privacy/nominee", { method: "PUT", body: n }),
  clearNominee: () => call("/privacy/nominee", { method: "DELETE" }),
  correctName: (full_name) => call("/privacy/profile", { method: "PATCH", body: { full_name } }),
  erasurePreview: () => call("/privacy/erasure-preview"),
  dataRequest: (kind, detail, confirm = "") => call("/privacy/requests", { method: "POST", body: { kind, detail, confirm } }),
  adminDataRequests: (status) => call(`/privacy/admin/requests?status=${status}`),
  adminDataRequest: (id) => call(`/privacy/admin/requests/${id}`),
  adminCompleteDataRequest: (id, note) => call(`/privacy/admin/requests/${id}/complete`, { method: "POST", body: { note } }),
  adminDeclineDataRequest: (id, note) => call(`/privacy/admin/requests/${id}/decline`, { method: "POST", body: { note } }),
  adminRetention: () => call("/privacy/admin/retention"),
  evidencePacks: () => call("/evidence/packs"),
  generatePack: () => call("/evidence/packs", { method: "POST" }),
  checkPack: (file) => { const f = new FormData(); f.append("file", file); return upload("/evidence/check", f); },
  adminOverview: () => call("/admin/overview"),
  adminUsers: (q = "") => call(`/admin/users?q=${encodeURIComponent(q)}`),
  adminUser: (id) => call(`/admin/users/${id}`),
  adminSetRole: (id, role) => call(`/admin/users/${id}/role`, { method: "PATCH", body: { role } }),
  adminSetActive: (id, is_active) => call(`/admin/users/${id}/active`, { method: "PATCH", body: { is_active } }),
  adminGrievances: (status = "") => call(`/admin/grievances?status=${status}`),
  adminUpdateGrievance: (id, status, resolution) =>
    call(`/admin/grievances/${id}`, { method: "PATCH", body: { status, resolution } }),
  adminTrail: (event = "") => call(`/admin/audit-trail?event=${event}`),
  adminNotifications: () => call("/admin/notifications"),
  adminTestEmail: () => call("/admin/notifications/test", { method: "POST" }),
  inventory: () => call("/model/inventory"),
};

export const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");
