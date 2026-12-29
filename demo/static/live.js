// Roshambo Archived Live Map — live.js
// Static local example snapshot only. No network calls or polling.

"use strict";

const ARCHIVE_LIVE_SNAPSHOT = {
  swarm_id: "archive-example-swarm",
  now: "2026-07-30T22:24:12Z",
  counters: {
    agents: 3,
    active_claims: 1,
    trails: 3,
    failures: 1,
  },
  agents: [
    {
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      framework: "aws-lambda-bedrock",
      host: "aws-lambda:eu-central-1:roshambo-worker",
      display_name: "lambda-worker-1",
      state: "win",
    },
    {
      agent_id: "c4e2d3c1-3333-4b22-8b3c-000000000003",
      framework: "local-cli-agent",
      host: "local-workstation-archive01",
      display_name: "cli-agent-a",
      state: "lose",
    },
    {
      agent_id: "d5f3e4d2-4444-4c33-9c4d-000000000004",
      framework: "local-cli-agent",
      host: "local-workstation-archive01",
      display_name: "cli-agent-b",
      state: "idle",
    },
  ],
  claims: [
    {
      resource: "s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/",
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      display_name: "lambda-worker-1",
      framework: "aws-lambda-bedrock",
      host: "aws-lambda:eu-central-1:roshambo-worker",
      intent: "apply the pending billing schema migration",
      ttl_label: "archived",
    },
  ],
  events: [
    {
      created_at: "2026-07-30T22:20:02Z",
      agent_id: "d5f3e4d2-4444-4c33-9c4d-000000000004",
      verb: "register_agent",
      resource: null,
      allowed: true,
      reason: null,
    },
    {
      created_at: "2026-07-30T22:24:10Z",
      agent_id: "b3f1c2b0-2222-4a11-9a2b-000000000001",
      verb: "claim",
      resource: "s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/",
      allowed: true,
      reason: null,
    },
    {
      created_at: "2026-07-30T22:24:11Z",
      agent_id: "c4e2d3c1-3333-4b22-8b3c-000000000003",
      verb: "claim",
      resource: "s3-prefix:example-archive-bucket/agent-runs/2026-07-30T22-24-00/",
      allowed: false,
      reason: "held by b3f1c2b0-2222-4a11-9a2b-000000000001 (apply the pending billing schema migration)",
    },
    {
      created_at: "2026-07-30T22:24:12Z",
      agent_id: "c4e2d3c1-3333-4b22-8b3c-000000000003",
      verb: "remember",
      resource: "trail:migrate billing schema",
      allowed: true,
      reason: null,
    },
  ],
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function shortId(aid) {
  const s = String(aid ?? "?").split("@")[0];
  return /^[0-9a-f-]{36}$/i.test(s) ? s.slice(0, 8) : s;
}

function fwIcon(fw) {
  return (String(fw || "??").replace(/[^a-z0-9]/gi, "").slice(0, 2) || "??").toUpperCase();
}

function fmtEvent(e) {
  const who = `<b>${esc(shortId(e.agent_id))}</b>`;
  if (e.verb === "register_agent") return `${who} joins the swarm`;
  if (e.verb === "claim" && e.allowed) return `${who} takes <i>${esc(e.resource)}</i>`;
  if (e.verb === "claim") {
    const m = /held by (\S+)/.exec(e.reason || "");
    return m ? `${who} was refused by ${esc(shortId(m[1]))}` : `${who} was refused`;
  }
  if (e.verb === "remember") return `${who} leaves a trail: ${esc(e.resource || "")}`;
  return `${who} ${esc(e.verb)}`;
}

function renderArchiveMap() {
  const d = ARCHIVE_LIVE_SNAPSHOT;
  document.getElementById("swarm").textContent = d.swarm_id;
  document.getElementById("clock").textContent = d.now.slice(11, 19) + " UTC (archived)";
  document.getElementById("cAgents").textContent = d.counters.agents;
  document.getElementById("cClaims").textContent = d.counters.active_claims;
  document.getElementById("cTrails").textContent = d.counters.trails;
  document.getElementById("cFails").textContent = d.counters.failures;

  const claimsBy = {};
  for (const cl of d.claims) {
    (claimsBy[cl.agent_id] = claimsBy[cl.agent_id] || []).push(cl);
  }

  const hosts = {};
  for (const a of d.agents) {
    (hosts[a.host] = hosts[a.host] || []).push(a);
  }

  const wrap = document.getElementById("hosts");
  wrap.innerHTML = "";
  for (const host of Object.keys(hosts).sort()) {
    const panel = document.createElement("div");
    panel.className = "hostPanel";
    panel.innerHTML = `<h3 title="${esc(host)}">${esc(host)}</h3>`;
    const tk = document.createElement("div");
    tk.className = "tokens";
    for (const a of hosts[host]) {
      const t = document.createElement("div");
      t.className = "token" + (a.state === "win" ? " win" : a.state === "lose" ? " lose" : "");
      const discVariant = a.framework.includes("aws") ? "disc--aws" : "disc--local";
      let chips = "";
      for (const cl of claimsBy[a.agent_id] || []) {
        chips += `<div class="claimChip" title="${esc(cl.resource)} — ${esc(cl.intent)}">${esc(cl.resource)} <span class="exp">${esc(cl.ttl_label)}</span></div>`;
      }
      t.innerHTML =
        `<div class="disc ${discVariant}">${fwIcon(a.framework)}</div>` +
        `<div class="nm" title="${esc(a.agent_id)}">${esc(a.display_name)}</div>` +
        `<div class="hb">${esc(a.framework)}</div>${chips}`;
      tk.appendChild(t);
    }
    panel.appendChild(tk);
    wrap.appendChild(panel);
  }

  document.getElementById("claimRows").innerHTML = d.claims
    .map(
      (cl) =>
        `<div class="claimRow"><span class="who">${esc(cl.display_name)}</span> ` +
        `<span class="meta">(${esc(cl.framework)} · ${esc(cl.host)})</span><br>` +
        `holds <span class="res">${esc(cl.resource)}</span> — ${esc(cl.intent)}</div>`
    )
    .join("");

  document.getElementById("feedLines").innerHTML = d.events
    .map((e) => `<div><span class="tm">${esc(e.created_at.slice(11, 19))}</span>${fmtEvent(e)}</div>`)
    .join("");
}

document.addEventListener("DOMContentLoaded", renderArchiveMap);
