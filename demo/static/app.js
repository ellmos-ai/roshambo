// Roshambo Archived Demo Frontend — app.js
// Static local examples only. No network calls, polling, or live database queries.

"use strict";

const ARCHIVE_SNAPSHOT = {
  swarm_id: "archive-example-swarm",
  counters: {
    agents: 3,
    active_claims: 1,
    trails: 3,
    failures: 1,
    facts: 0,
  },
  claims: [
    {
      resource: "s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/",
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      display_name: "lambda-worker-1",
      intent: "apply the pending billing schema migration",
      acquired_at: "2026-07-30T22:24:10Z",
      expires_at: "2026-07-30T22:29:10Z",
      framework: "aws-lambda-bedrock",
      host: "aws-lambda:eu-central-1:roshambo-worker",
    },
  ],
  denials: [
    {
      trail_id: "archive-trail-3",
      agent_id: "c4e2d3c1-3333-4b22-8b3c-000000000003",
      topic: "migrate billing schema",
      evidence:
        "lost the race for s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/: " +
        "held by b3f1c2b0-2222-4a11-9a2b-000000000001 (apply the pending billing schema migration)",
      created_at: "2026-07-30T22:24:11Z",
      framework: "local-cli-agent",
      host: "local-workstation-archive01",
      display_name: "cli-agent-a",
      resource: "s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/",
      held_by: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      holder_framework: "aws-lambda-bedrock",
      holder_display_name: "lambda-worker-1",
      holder_intent: "apply the pending billing schema migration",
    },
  ],
  trails: [
    {
      trail_id: "archive-trail-1",
      topic: "migrate billing schema",
      approach: "ran the migration directly against the primary with no lock timeout",
      outcome: "failure",
      evidence: "migration blocked on a long-running report query, timed out after 30s",
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000002",
      created_at: "2026-07-30T20:15:00Z",
      artifact_uri: null,
      distance: 0.083,
      strength: 2.0,
    },
    {
      trail_id: "archive-trail-2",
      topic: "migrate billing schema",
      approach: "added a short lock_timeout and retried on 55P03 before migrating",
      outcome: "success",
      evidence: "migration completed in 4.2s after two retries",
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      created_at: "2026-07-30T21:10:00Z",
      artifact_uri: null,
      distance: 0.091,
      strength: 1.0,
    },
    {
      trail_id: "archive-trail-3",
      topic: "migrate billing schema",
      approach: "apply the pending billing schema migration",
      outcome: "abandoned",
      evidence:
        "lost the race for s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/: " +
        "held by b3f1c2b0-2222-4a11-9a2b-000000000001 (apply the pending billing schema migration)",
      agent_id: "c4e2d3c1-3333-4b22-8b3c-000000000003",
      created_at: "2026-07-30T22:24:11Z",
      artifact_uri: null,
      distance: 0.02,
      strength: 1.0,
    },
  ],
};

function formatUtcTimestamp(isoString) {
  try {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return isoString;
    return date.toISOString().replace("T", " ").slice(0, 19) + " UTC";
  } catch (e) {
    return isoString;
  }
}

function escapeHtml(text) {
  const map = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  };
  return String(text ?? "").replace(/[&<>"']/g, (m) => map[m]);
}

function showSearchError(message) {
  const errorEl = document.getElementById("search-error");
  errorEl.textContent = message;
  errorEl.classList.add("show");
}

function clearSearchError() {
  const errorEl = document.getElementById("search-error");
  errorEl.textContent = "";
  errorEl.classList.remove("show");
}

function badgeClassFor(framework) {
  const name = framework.toLowerCase();
  if (name.includes("aws") || name.includes("lambda")) return "system-aws";
  const palette = ["system-local", "system-alt-a", "system-alt-b"];
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  return palette[hash % palette.length];
}

function renderSystemCell(row) {
  const framework = row.framework;
  if (!framework) {
    return '<span class="system-badge system-unknown">unknown origin</span>';
  }
  const badgeClass = `system-badge ${badgeClassFor(framework)}`;
  const host = row.host ? `<div class="system-host">${escapeHtml(row.host)}</div>` : "";
  return `<span class="${badgeClass}">${escapeHtml(framework)}</span>${host}`;
}

function displayLabel(row) {
  return escapeHtml(row.display_name || row.agent_id || "—");
}

function shortId(id) {
  if (!id) return "—";
  return id.length > 13 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id;
}

function renderStatus() {
  const c = ARCHIVE_SNAPSHOT.counters;
  document.getElementById("swarm-id").textContent = ARCHIVE_SNAPSHOT.swarm_id;
  document.getElementById("tile-agents").textContent = c.agents;
  document.getElementById("tile-active-claims").textContent = c.active_claims;
  document.getElementById("tile-trails").textContent = c.trails;
  document.getElementById("tile-failures").textContent = c.failures;
  document.getElementById("tile-facts").textContent = c.facts;
}

function renderClaims() {
  const tbody = document.getElementById("claims-tbody");
  const claims = ARCHIVE_SNAPSHOT.claims;
  tbody.innerHTML = claims
    .map(
      (claim) => `
      <tr>
        <td>${escapeHtml(claim.resource)}</td>
        <td>${renderSystemCell(claim)}</td>
        <td>${displayLabel(claim)}</td>
        <td>${escapeHtml(claim.intent)}</td>
        <td>${formatUtcTimestamp(claim.acquired_at)}</td>
        <td>${formatUtcTimestamp(claim.expires_at)}</td>
      </tr>
    `
    )
    .join("");
}

function renderDenials() {
  const tbody = document.getElementById("denials-tbody");
  const denials = ARCHIVE_SNAPSHOT.denials;
  tbody.innerHTML = denials
    .map((denial) => {
      const asked = renderSystemCell(denial);
      const holderFramework = denial.holder_framework
        ? `<span class="system-badge ${badgeClassFor(denial.holder_framework)}">${escapeHtml(denial.holder_framework)}</span>`
        : "";
      const holderIntent = `<div class="denial-intent">${escapeHtml(denial.holder_intent || denial.evidence)}</div>`;
      const holderLabel = denial.holder_display_name
        ? escapeHtml(denial.holder_display_name)
        : escapeHtml(shortId(denial.held_by));
      return `
        <tr>
          <td>${escapeHtml(denial.resource)}</td>
          <td>${asked}</td>
          <td class="denial-holder">${holderLabel}</td>
          <td>${holderFramework}${holderIntent}</td>
          <td>${formatUtcTimestamp(denial.created_at)}</td>
        </tr>
      `;
    })
    .join("");
}

function renderResultCard(hit) {
  const badgeClass = `outcome-badge ${hit.outcome}`;
  const badgeText = hit.outcome.charAt(0).toUpperCase() + hit.outcome.slice(1);
  return `
    <div class="result-card">
      <div class="result-card-header">
        <span class="${badgeClass}">${badgeText}</span>
        <div>
          <p class="result-topic">${escapeHtml(hit.topic)}</p>
        </div>
      </div>
      <p class="result-approach"><strong>Approach:</strong> ${escapeHtml(hit.approach)}</p>
      <p class="result-evidence"><strong>Evidence:</strong> ${escapeHtml(hit.evidence)}</p>
      <div class="result-metadata">
        <div class="metadata-item">
          <span class="metadata-label">Distance</span>
          <span class="metadata-value">${hit.distance.toFixed(3)}</span>
        </div>
        <div class="metadata-item">
          <span class="metadata-label">Strength</span>
          <span class="metadata-value">${hit.strength.toFixed(3)}</span>
        </div>
        <div class="metadata-item">
          <span class="metadata-label">Agent</span>
          <span class="metadata-value">${escapeHtml(hit.agent_id)}</span>
        </div>
        <div class="metadata-item">
          <span class="metadata-label">Created</span>
          <span class="metadata-value">${formatUtcTimestamp(hit.created_at)}</span>
        </div>
      </div>
    </div>
  `;
}

function executeSearch() {
  clearSearchError();
  const query = document.getElementById("search-query").value.trim();
  const limit = parseInt(document.getElementById("search-limit").value, 10) || 5;

  if (!query) {
    showSearchError("Please enter a search query.");
    return;
  }
  if (limit < 1 || limit > 50) {
    showSearchError("Limit must be between 1 and 50.");
    return;
  }

  const checkedOutcomes = Array.from(document.querySelectorAll(".outcome-checkbox:checked")).map(
    (cb) => cb.value
  );
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);

  const hits = ARCHIVE_SNAPSHOT.trails
    .filter((trail) => {
      if (checkedOutcomes.length > 0 && !checkedOutcomes.includes(trail.outcome)) {
        return false;
      }
      const haystack = `${trail.topic} ${trail.approach} ${trail.evidence}`.toLowerCase();
      return tokens.some((tok) => haystack.includes(tok));
    })
    .slice(0, limit);

  const resultsEl = document.getElementById("recall-results");
  if (hits.length === 0) {
    resultsEl.innerHTML =
      '<div class="empty-results">No local example entries matched this query.</div>';
  } else {
    resultsEl.innerHTML = hits.map((hit) => renderResultCard(hit)).join("");
  }
}

function attachSearchListeners() {
  document.getElementById("search-button").addEventListener("click", executeSearch);
  document.getElementById("search-query").addEventListener("keypress", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      executeSearch();
    }
  });
}

function applySearchFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const query = params.get("query");
  if (!query) return;

  document.getElementById("search-query").value = query;
  const limit = params.get("limit");
  if (limit) document.getElementById("search-limit").value = limit;

  const outcomes = (params.get("outcomes") || "")
    .split(",")
    .map((o) => o.trim())
    .filter(Boolean);
  document.querySelectorAll(".outcome-checkbox").forEach((checkbox) => {
    checkbox.checked = outcomes.includes(checkbox.value);
  });

  executeSearch();
}

document.addEventListener("DOMContentLoaded", () => {
  renderStatus();
  renderClaims();
  renderDenials();
  attachSearchListeners();
  applySearchFromUrl();
});
