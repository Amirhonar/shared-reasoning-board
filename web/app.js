const state = {
  overview: null,
  tasks: [],
  events: [],
  approvals: [],
  bindings: [],
  locks: [],
  artifacts: [],
  capabilities: [],
  supervisionPolicies: [],
  supervisionAlerts: [],
  reviews: [],
  reviewerStatus: null,
  selectedTask: "",
};

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>'"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
const shortId = (value) => value ? String(value).slice(-8) : "-";
const formatTime = (value) => value ? new Date(value).toLocaleString() : "";

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {"Content-Type": "application/json"},
    ...options,
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed: ${response.status}`);
  return body;
}

async function refresh() {
  try {
    const [overview, tasks, events, approvals, bindings, locks, artifacts, capabilities, supervisionPolicies, supervisionAlerts, reviews, reviewerStatus] = await Promise.all([
      api("/api/overview"), api("/api/tasks"), api("/api/events?limit=500"), api("/api/approvals"),
      api("/api/bindings"), api("/api/locks"), api("/api/artifacts"), api("/api/capabilities"),
      api("/api/supervision/policies"), api("/api/supervision/alerts"), api("/api/reviews?limit=200"),
      api("/api/reviewer/status"),
    ]);
    Object.assign(state, {overview, tasks, events, approvals, bindings, locks, artifacts, capabilities, supervisionPolicies, supervisionAlerts, reviews, reviewerStatus});
    setConnection(true);
    render();
  } catch (error) {
    setConnection(false, error.message);
  }
}

function setConnection(online, detail = "") {
  const holder = $(".connection");
  holder.classList.toggle("online", online);
  $("#connection-label").textContent = online ? "Live" : (detail || "Disconnected");
}

function render() {
  renderStats(); renderTasks(); renderTimeline(); renderApprovals(); renderSupervision(); renderAgents(); renderResources();
}

function renderStats() {
  const o = state.overview || {};
  $("#project-root").textContent = o.project_root || "Local board";
  $("#stat-tasks").textContent = o.tasks || 0;
  $("#stat-events").textContent = o.events || 0;
  $("#stat-pending").textContent = o.pending_approvals || 0;
  $("#stat-bindings").textContent = o.active_bindings || 0;
  $("#stat-locks").textContent = o.active_locks || 0;
  $("#stat-artifacts").textContent = o.artifacts || 0;
  $("#approval-badge").textContent = o.pending_approvals || 0;
  $("#supervision-badge").textContent = o.open_supervision_alerts || 0;
}

function renderTasks() {
  const allActive = !state.selectedTask;
  const rows = [`<button class="task-item ${allActive ? "active" : ""}" data-task=""><strong>All activity</strong><span>${state.events.length} loaded events</span></button>`];
  for (const task of state.tasks) {
    rows.push(`<button class="task-item ${state.selectedTask === task.id ? "active" : ""}" data-task="${escapeHtml(task.id)}"><strong>${escapeHtml(task.title)}</strong><span>${escapeHtml(shortId(task.id))} · ${escapeHtml(task.status)}</span></button>`);
  }
  $("#task-list").innerHTML = rows.join("");
  document.querySelectorAll(".task-item").forEach(button => button.addEventListener("click", () => {
    state.selectedTask = button.dataset.task || "";
    renderTasks(); renderTimeline(); renderSupervision();
  }));
}

function eventExcerpt(event) {
  const payload = event.payload || {};
  const value = payload.text || payload.summary || payload.prompt || payload.command || payload.reason || payload.artifact_path || "";
  return String(value).slice(0, 900);
}

function eventClass(type) {
  if (type === "agent_visible_thinking" || type === "agent_visible_output" || type === "external_thought_summary") return "visible";
  if (type === "intent_to_act") return "intent";
  if (type === "tool_call_finished" || type.includes("verification") || type.includes("artifact")) return "result";
  if (type === "supervision_alert" || type === "reasoning_fields_excluded" || type.includes("blocked") || type.includes("gap")) return "excluded";
  return "";
}

function renderSupervision() {
  const alerts = state.supervisionAlerts.filter(alert => alert.status === "open" && (!state.selectedTask || alert.task_id === state.selectedTask));
  const latestReviews = new Map();
  for (const review of state.reviews) {
    if (!latestReviews.has(review.alert_id)) latestReviews.set(review.alert_id, review);
  }
  const reviewer = state.reviewerStatus || {};
  const config = reviewer.config || {};
  $("#reviewer-status").textContent = config.enabled
    ? `Automatic ${config.backend || "Codex"} review is on (${config.max_dispatches_per_hour || 0}/hour, ${reviewer.pending_requests || 0} waiting)`
    : `Automatic review is off (${reviewer.pending_requests || 0} waiting)`;
  $("#reviewer-status").classList.toggle("enabled", Boolean(config.enabled));
  $("#supervision-alert-list").innerHTML = alerts.map(alert => {
    const review = latestReviews.get(alert.id);
    let reviewMarkup = `<div class="review-status queued"><strong>Peer review</strong><span>Waiting for an eligible reviewer dispatch</span></div>`;
    if (review?.status === "running") {
      reviewMarkup = `<div class="review-status running"><strong>${escapeHtml(review.reviewer_agent)} review running</strong><span>Started ${escapeHtml(formatTime(review.started_at))}</span></div>`;
    } else if (review?.status === "failed") {
      reviewMarkup = `<div class="review-status failed"><strong>${escapeHtml(review.reviewer_agent)} review failed</strong><span>${escapeHtml(review.error || "Human review required")}</span></div>`;
    } else if (review?.status === "completed") {
      const verdict = review.verdict || {};
      reviewMarkup = `<div class="review-status completed ${escapeHtml(verdict.verdict || "")}"><div class="review-heading"><strong>${escapeHtml(review.reviewer_agent)}: ${escapeHtml((verdict.verdict || "reviewed").replaceAll("_", " "))}</strong><span>${escapeHtml(verdict.confidence || "")} confidence</span></div><p>${escapeHtml(verdict.summary || verdict.rationale || "Review completed")}</p>${verdict.correction ? `<div class="review-correction"><strong>Correction</strong><span>${escapeHtml(verdict.correction)}</span></div>` : ""}</div>`;
    }
    return `<article class="supervision-alert ${escapeHtml(alert.severity)}"><div><h3>${escapeHtml(alert.reason)}</h3><p>${escapeHtml(alert.target_agent)} · ${escapeHtml(shortId(alert.task_id))} · ${escapeHtml(alert.id)}</p><div class="supervision-evidence">${escapeHtml((alert.evidence?.out_of_scope_resources || alert.evidence?.denied_resources || []).join(", "))}</div>${reviewMarkup}</div><div class="supervision-actions"><button class="secondary" data-alert-action="acknowledge" data-alert-id="${escapeHtml(alert.id)}">Acknowledge</button><button class="primary" data-alert-action="resolve" data-alert-id="${escapeHtml(alert.id)}">Resolve</button><button class="danger" data-alert-action="dismiss" data-alert-id="${escapeHtml(alert.id)}">Dismiss</button></div></article>`;
  }).join("") || `<div class="empty">No open supervision alerts.</div>`;
  const policies = state.supervisionPolicies.filter(policy => !state.selectedTask || policy.task_id === state.selectedTask);
  $("#supervision-policy-list").innerHTML = policies.map(policy => `<article class="supervision-policy"><div class="policy-top"><strong>${escapeHtml(policy.name)}</strong><span>${escapeHtml(policy.mode)} · ${escapeHtml(policy.status)}</span></div><p>${escapeHtml(policy.target_agent || "all agents")} · task ${escapeHtml(shortId(policy.task_id))}</p><div class="supervision-evidence">${escapeHtml((policy.allowed_resources || []).join(", ") || "No resource allowlist")}</div></article>`).join("") || `<div class="empty">No supervision policies.</div>`;
  document.querySelectorAll("[data-alert-action]").forEach(button => button.addEventListener("click", () => updateSupervisionAlert(button.dataset.alertId, button.dataset.alertAction)));
}

async function updateSupervisionAlert(id, action) {
  const resolution = window.prompt(`${action} reason:`);
  if (resolution === null) return;
  await api(`/api/supervision/alerts/${id}/${action}`, {method: "POST", body: JSON.stringify({resolution, resolved_by: "human-ui"})});
  await refresh();
}

function renderTimeline() {
  const filter = $("#event-filter").value;
  const selected = state.tasks.find(task => task.id === state.selectedTask);
  $("#timeline-title").textContent = selected ? selected.title : "All activity";
  $("#timeline-subtitle").textContent = selected ? selected.description || selected.id : "Visible outputs, intents, actions, and evidence";
  const events = [...state.events].filter(event => (!state.selectedTask || event.task_id === state.selectedTask) && (!filter || event.event_type === filter));
  if (!events.length) {
    $("#timeline").innerHTML = `<div class="empty">No matching events yet.</div>`;
    return;
  }
  $("#timeline").innerHTML = events.map(event => `<article class="event ${eventClass(event.event_type)}" data-event="${escapeHtml(event.id)}"><div class="event-top"><span class="event-type">${escapeHtml(event.event_type.replaceAll("_", " "))}</span><time>${escapeHtml(formatTime(event.timestamp))}</time></div><h3>${escapeHtml(event.summary)}</h3><div class="excerpt">${escapeHtml(eventExcerpt(event))}</div><div class="agent">${escapeHtml(event.agent_id)} · ${escapeHtml(event.source)} · ${escapeHtml(shortId(event.task_id))}</div></article>`).join("");
  document.querySelectorAll(".event").forEach(row => row.addEventListener("click", () => openEvent(row.dataset.event)));
}

function approvalIntent(approval) {
  return state.events.find(event => event.id === approval.event_id) || {};
}

function renderApprovals() {
  const approvals = state.approvals.filter(item => item.status === "pending");
  if (!approvals.length) {
    $("#approval-list").innerHTML = `<div class="empty">No actions are waiting for review.</div>`;
    return;
  }
  $("#approval-list").innerHTML = approvals.map(approval => {
    const event = approvalIntent(approval);
    const input = event.payload?.command || JSON.stringify(event.payload?.tool_input || {}, null, 2);
    return `<article class="approval"><div><h2>${escapeHtml(event.summary || "Pending action")}</h2><p>${escapeHtml(event.payload?.reason || "No reason supplied")}</p><code>${escapeHtml(input)}</code><p>${escapeHtml(event.agent_id || "agent")} · task ${escapeHtml(shortId(approval.task_id))} · ${escapeHtml(approval.id)}</p></div><div class="approval-actions"><button class="primary" data-decision="approve" data-id="${escapeHtml(approval.id)}">Approve</button><button class="danger" data-decision="reject" data-id="${escapeHtml(approval.id)}">Reject</button></div></article>`;
  }).join("");
  document.querySelectorAll("[data-decision]").forEach(button => button.addEventListener("click", () => decideApproval(button.dataset.id, button.dataset.decision)));
}

async function decideApproval(id, decision) {
  const reason = window.prompt(`${decision === "approve" ? "Approval" : "Rejection"} reason:`);
  if (reason === null) return;
  try {
    await api(`/api/approvals/${id}/${decision}`, {method: "POST", body: JSON.stringify({reason, decided_by: "human-ui"})});
    await refresh();
  } catch (error) { window.alert(error.message); }
}

function renderAgents() {
  $("#agent-list").innerHTML = state.capabilities.map(agent => `<article class="agent-card ${agent.installed ? "" : "offline"}"><h2>${escapeHtml(agent.display_name)}</h2><span class="status">${agent.installed ? "Installed" : "Not detected"}</span><dl><dt>Integration</dt><dd>${escapeHtml(agent.integration)}</dd><dt>Capture</dt><dd>${escapeHtml(agent.capture)}</dd><dt>Enforcement</dt><dd>${escapeHtml(agent.enforcement)}</dd><dt>Configured</dt><dd>${agent.config_exists ? "Yes" : "No"}</dd></dl></article>`).join("");
  $("#binding-rows").innerHTML = state.bindings.map(binding => `<tr><td>${escapeHtml(binding.agent_id)}</td><td>${escapeHtml(shortId(binding.task_id))}</td><td>${escapeHtml(binding.workspace)}</td><td>${escapeHtml(binding.session_id || "workspace default")}</td><td>${escapeHtml(formatTime(binding.last_seen_at))}</td></tr>`).join("") || `<tr><td colspan="5">No active task bindings.</td></tr>`;
}

function renderResources() {
  $("#lock-list").innerHTML = state.locks.map(lock => `<div class="resource-item"><strong>${escapeHtml(lock.resource)}</strong><span>${escapeHtml(lock.agent_id)} · task ${escapeHtml(shortId(lock.task_id))} · expires ${escapeHtml(formatTime(lock.expires_at))}</span></div>`).join("") || `<div class="empty">No active locks.</div>`;
  $("#artifact-list").innerHTML = state.artifacts.map(artifact => `<div class="resource-item"><strong>${escapeHtml(artifact.summary || artifact.path)}</strong><span>${escapeHtml(artifact.path)} · task ${escapeHtml(shortId(artifact.task_id))}</span></div>`).join("") || `<div class="empty">No artifacts recorded.</div>`;
}

function openEvent(id) {
  const event = state.events.find(item => item.id === id);
  if (!event) return;
  $("#dialog-title").textContent = event.summary || event.event_type;
  $("#dialog-content").textContent = JSON.stringify(event, null, 2);
  $("#event-dialog").showModal();
}

document.querySelectorAll(".tab").forEach(tab => tab.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach(item => item.classList.toggle("active", item === tab));
  document.querySelectorAll(".view").forEach(view => view.classList.toggle("active", view.id === `view-${tab.dataset.view}`));
}));
$("#event-filter").addEventListener("change", renderTimeline);
$("#dialog-close").addEventListener("click", () => $("#event-dialog").close());
$("#new-task").addEventListener("click", async () => {
  const title = window.prompt("Task title:");
  if (!title) return;
  const description = window.prompt("Task description:") || "";
  try {
    const task = await api("/api/tasks", {method: "POST", body: JSON.stringify({title, description})});
    state.selectedTask = task.id;
    await refresh();
  } catch (error) { window.alert(error.message); }
});

$("#new-policy").addEventListener("click", async () => {
  if (!state.selectedTask) { window.alert("Select a task first."); return; }
  const name = window.prompt("Policy name:");
  if (!name) return;
  const mode = (window.prompt("Mode: observe, warn, or block", "warn") || "warn").trim();
  if (!["observe", "warn", "block"].includes(mode)) { window.alert("Invalid mode."); return; }
  const agent = (window.prompt("Target agent (blank for all):") || "").trim();
  const allowed = (window.prompt("Allowed files or folders, comma separated:") || "").split(",").map(value => value.trim()).filter(Boolean);
  const reviewer = (window.prompt("Reviewer agent (blank for none):") || "").trim();
  await api("/api/supervision/policies", {method: "POST", body: JSON.stringify({task_id: state.selectedTask, name, mode, target_agent: agent, allowed_resources: allowed, reviewer_agent: reviewer, created_by: "human-ui"})});
  await refresh();
});

refresh();
setInterval(refresh, 4000);
