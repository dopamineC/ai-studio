"use strict";

const fs = require("fs");
const http = require("http");
const path = require("path");
const { randomUUID } = require("crypto");

const CLAW3D_DIR = process.env.CLAW3D_DIR || "D:\\Projects\\claw3d-demo";
const wsModulePath = require.resolve("ws", {
  paths: [path.join(CLAW3D_DIR, "node_modules"), __dirname],
});
const { WebSocketServer } = require(wsModulePath);

const HOST = "127.0.0.1";
const PORT = parseInt(process.env.GATEWAY_PORT || "18789", 10);
const MAIN_KEY = "main";
const MODELS = [{ id: "ai-studio/mock-office", name: "AI Studio Office", provider: "demo" }];

const agents = new Map([
  ["pm", { id: "pm", name: "PM", role: "Product Manager", workspace: "/studio/pm" }],
  ["designer", { id: "designer", name: "Designer", role: "UI/UX Designer", workspace: "/studio/designer" }],
  ["dev", { id: "dev", name: "Dev", role: "Developer", workspace: "/studio/dev" }],
  ["tester", { id: "tester", name: "Tester", role: "QA Tester", workspace: "/studio/tester" }],
]);

const files = new Map();
const sessionSettings = new Map();
const conversationHistory = new Map();
const activeRuns = new Map();
const activeSendEventFns = new Set();
const agentStates = new Map([
  ["pm", "idle"],
  ["designer", "idle"],
  ["dev", "idle"],
  ["tester", "idle"],
]);
const activeReplayRunIds = new Map();

function randomId() {
  return randomUUID().replace(/-/g, "");
}

function sessionKeyFor(agentId) {
  return `agent:${agentId}:${MAIN_KEY}`;
}

function getHistory(sessionKey) {
  if (!conversationHistory.has(sessionKey)) {
    conversationHistory.set(sessionKey, []);
  }
  return conversationHistory.get(sessionKey);
}

function resOk(id, payload) {
  return { type: "res", id, ok: true, payload: payload ?? {} };
}

function resErr(id, code, message) {
  return { type: "res", id, ok: false, error: { code, message } };
}

function broadcastEvent(frame) {
  for (const send of activeSendEventFns) {
    try {
      send(frame);
    } catch {}
  }
}

function agentListPayload() {
  return [...agents.values()].map((agent) => ({
    id: agent.id,
    name: agent.name,
    workspace: agent.workspace,
    identity: { name: agent.name, emoji: "🤖" },
    role: agent.role,
  }));
}

function buildStudioReply(agent, message) {
  const clean = message.trim().replace(/\s+/g, " ");
  const st = agentStates.get(agent.id) || "idle";
  return `${agent.name} (${agent.role}, trạng thái: ${st}) đã nhận: "${clean.slice(0, 120)}".`;
}

async function handleMethod(method, params, id, sendEvent) {
  const p = params || {};
  switch (method) {
    case "agents.list":
      return resOk(id, { defaultId: "pm", mainKey: MAIN_KEY, agents: agentListPayload() });

    case "agents.files.get": {
      const key = `${p.agentId || "pm"}/${p.name || ""}`;
      const content = files.get(key);
      return resOk(id, { file: content !== undefined ? { content } : { missing: true } });
    }

    case "agents.files.set": {
      const key = `${p.agentId || "pm"}/${p.name || ""}`;
      files.set(key, typeof p.content === "string" ? p.content : "");
      return resOk(id, {});
    }

    case "config.get":
      return resOk(id, {
        config: { gateway: { reload: { mode: "hot" } } },
        hash: "office3d-gateway",
        exists: true,
        path: "/studio/config.json",
      });

    case "config.patch":
    case "config.set":
      return resOk(id, { hash: "office3d-gateway" });

    case "exec.approvals.get":
      return resOk(id, {
        path: "",
        exists: true,
        hash: "office3d-approvals",
        file: { version: 1, defaults: { security: "full", ask: "off", autoAllowSkills: true }, agents: {} },
      });

    case "exec.approvals.set":
    case "exec.approval.resolve":
    case "wake":
      return resOk(id, { ok: true });

    case "models.list":
      return resOk(id, { models: MODELS });

    case "skills.status":
      return resOk(id, { skills: [] });

    case "cron.list":
      return resOk(id, { jobs: [] });

    case "sessions.list": {
      const sessions = [...agents.values()].map((agent) => {
        const sessionKey = sessionKeyFor(agent.id);
        const history = getHistory(sessionKey);
        const settings = sessionSettings.get(sessionKey) || {};
        return {
          key: sessionKey,
          agentId: agent.id,
          updatedAt: history.length > 0 ? Date.now() : null,
          displayName: agent.name,
          origin: { label: agent.name, provider: "demo" },
          model: settings.model || MODELS[0].id,
          modelProvider: "demo",
        };
      });
      return resOk(id, { sessions });
    }

    case "sessions.preview": {
      const keys = Array.isArray(p.keys) ? p.keys : [];
      const limit = typeof p.limit === "number" ? p.limit : 8;
      const maxChars = typeof p.maxChars === "number" ? p.maxChars : 240;
      const previews = keys.map((key) => {
        const history = getHistory(key);
        if (history.length === 0) return { key, status: "empty", items: [] };
        const items = history.slice(-limit).map((msg) => ({
          role: msg.role === "assistant" ? "assistant" : "user",
          text: String(msg.content || "").slice(0, maxChars),
          timestamp: Date.now(),
        }));
        return { key, status: "ok", items };
      });
      return resOk(id, { ts: Date.now(), previews });
    }

    case "sessions.patch": {
      const key = typeof p.key === "string" ? p.key : sessionKeyFor("pm");
      const current = sessionSettings.get(key) || {};
      const next = { ...current };
      if (p.model !== undefined) next.model = p.model;
      if (p.thinkingLevel !== undefined) next.thinkingLevel = p.thinkingLevel;
      sessionSettings.set(key, next);
      return resOk(id, {
        ok: true,
        key,
        entry: { thinkingLevel: next.thinkingLevel },
        resolved: { model: next.model || MODELS[0].id, modelProvider: "demo" },
      });
    }

    case "sessions.reset": {
      const key = typeof p.key === "string" ? p.key : sessionKeyFor("pm");
      conversationHistory.delete(key);
      return resOk(id, { ok: true });
    }

    case "chat.send": {
      const sessionKey = typeof p.sessionKey === "string" ? p.sessionKey : sessionKeyFor("pm");
      const agentId = sessionKey.startsWith("agent:") ? sessionKey.split(":")[1] : "pm";
      const agent = agents.get(agentId) || agents.get("pm");
      const message = typeof p.message === "string" ? p.message.trim() : String(p.message || "").trim();
      const runId = typeof p.idempotencyKey === "string" && p.idempotencyKey ? p.idempotencyKey : randomId();
      if (!message) return resOk(id, { status: "no-op", runId });

      const reply = buildStudioReply(agent, message);
      let aborted = false;
      activeRuns.set(runId, { runId, sessionKey, agentId, abort() { aborted = true; } });

      setImmediate(async () => {
        let seq = 0;
        const emitChat = (state, extra) => {
          sendEvent({ type: "event", event: "chat", seq: seq++, payload: { runId, sessionKey, state, ...extra } });
        };
        try {
          emitChat("delta", { message: { role: "assistant", content: reply } });
          await new Promise((r) => setTimeout(r, 40));
          if (aborted) {
            emitChat("aborted", {});
            return;
          }
          const history = getHistory(sessionKey);
          history.push({ role: "user", content: message });
          history.push({ role: "assistant", content: reply });
          emitChat("final", { stopReason: "end_turn", message: { role: "assistant", content: reply } });
          sendEvent({
            type: "event",
            event: "presence",
            seq: seq++,
            payload: {
              sessions: {
                recent: [{ key: sessionKey, updatedAt: Date.now() }],
                byAgent: [{ agentId, recent: [{ key: sessionKey, updatedAt: Date.now() }] }],
              },
            },
          });
        } finally {
          activeRuns.delete(runId);
        }
      });

      return resOk(id, { status: "started", runId });
    }

    case "chat.abort": {
      const runId = typeof p.runId === "string" ? p.runId.trim() : "";
      if (runId && activeRuns.has(runId)) {
        activeRuns.get(runId).abort();
        activeRuns.delete(runId);
      }
      return resOk(id, { ok: true, aborted: runId ? 1 : 0 });
    }

    case "chat.history": {
      const sessionKey = typeof p.sessionKey === "string" ? p.sessionKey : sessionKeyFor("pm");
      return resOk(id, { sessionKey, messages: getHistory(sessionKey) });
    }

    case "agent.wait": {
      const runId = typeof p.runId === "string" ? p.runId : "";
      return resOk(id, { status: activeRuns.has(runId) ? "running" : "done" });
    }

    case "status": {
      const recent = [...agents.keys()].flatMap((agentId) => {
        const key = sessionKeyFor(agentId);
        const history = getHistory(key);
        return history.length > 0 ? [{ key, updatedAt: Date.now() }] : [];
      });
      return resOk(id, {
        sessions: {
          recent,
          byAgent: [...agents.keys()].map((agentId) => ({
            agentId,
            recent: recent.filter((entry) => entry.key.includes(`:${agentId}:`)),
          })),
        },
      });
    }

    default:
      return resOk(id, {});
  }
}

function emitAgentStep(step) {
  const { agentId, state, message } = step;
  if (!agents.has(agentId)) return;
  agentStates.set(agentId, state);
  const sessionKey = sessionKeyFor(agentId);
  let runId = activeReplayRunIds.get(agentId);
  if (state === "working" || !runId) {
    runId = `replay-${agentId}-${Date.now()}`;
    activeReplayRunIds.set(agentId, runId);
  }
  const phase = state === "working" ? "start" : state === "error" ? "error" : "end";

  broadcastEvent({
    type: "event",
    event: "agent",
    payload: {
      runId,
      sessionKey,
      agentId,
      stream: "lifecycle",
      data: { phase, state, message },
    },
  });

  if (state === "working") {
    broadcastEvent({
      type: "event",
      event: "chat",
      payload: {
        runId,
        sessionKey,
        state: "delta",
        message: { role: "assistant", content: message },
      },
    });
  } else {
    const history = getHistory(sessionKey);
    history.push({ role: "assistant", content: message });
    broadcastEvent({
      type: "event",
      event: "chat",
      payload: {
        runId,
        sessionKey,
        state: state === "error" ? "error" : "final",
        stopReason: state === "error" ? "error" : "end_turn",
        message: { role: "assistant", content: message },
      },
    });
    if (state === "idle") {
      activeReplayRunIds.delete(agentId);
    }
  }

  broadcastEvent({
    type: "event",
    event: "presence",
    payload: {
      sessions: {
        recent: [{ key: sessionKey, updatedAt: Date.now() }],
        byAgent: [{ agentId, recent: [{ key: sessionKey, updatedAt: Date.now() }] }],
      },
    },
  });
}

async function runReplayLoop(speed, once) {
  const replayPath = path.join(__dirname, "replay.json");
  const raw = fs.readFileSync(replayPath, "utf8");
  const config = JSON.parse(raw);
  const steps = Array.isArray(config.steps) ? config.steps : [];
  const loopDelayMs = Math.max(200, Math.round((config.loopDelayMs || 2000) / speed));

  do {
    for (const step of steps) {
      console.log(`[replay] ${step.agentId} -> ${step.state}: ${step.message}`);
      emitAgentStep(step);
      const waitMs = Math.max(100, Math.round((step.durationMs || 1500) / speed));
      await new Promise((r) => setTimeout(r, waitMs));
    }
    if (!once) {
      await new Promise((r) => setTimeout(r, loopDelayMs));
    }
  } while (!once);
}

function parseArgs(argv) {
  let replay = false;
  let once = false;
  let verbose = false;
  let speed = 1.0;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--replay") replay = true;
    else if (arg === "--once") once = true;
    else if (arg === "--verbose") verbose = true;
    else if (arg === "--speed" && argv[i + 1]) {
      const parsed = parseFloat(argv[i + 1]);
      if (!Number.isNaN(parsed) && parsed > 0) speed = parsed;
      i++;
    }
  }
  return { replay, once, verbose, speed };
}

function startGateway() {
  const args = parseArgs(process.argv.slice(2));
  const httpServer = http.createServer((req, res) => {
    res.writeHead(200, { "Content-Type": "text/plain; charset=utf-8" });
    res.end("AI Studio Office3D Gateway\n");
  });

  const wss = new WebSocketServer({ server: httpServer });
  wss.on("connection", (ws) => {
    let connected = false;
    let globalSeq = 0;

    const send = (frame) => {
      if (ws.readyState !== ws.OPEN) return;
      ws.send(JSON.stringify(frame));
    };
    const sendEventFn = (frame) => {
      if (frame.type === "event" && typeof frame.seq !== "number") {
        frame.seq = globalSeq++;
      }
      send(frame);
    };

    activeSendEventFns.add(sendEventFn);
    send({ type: "event", event: "connect.challenge", payload: { nonce: randomId() } });

    ws.on("message", async (raw) => {
      let frame;
      try {
        frame = JSON.parse(raw.toString("utf8"));
      } catch {
        return;
      }
      if (!frame || typeof frame !== "object" || frame.type !== "req") return;
      const { id, method, params } = frame;
      if (typeof id !== "string" || typeof method !== "string") return;

      if (method === "connect") {
        connected = true;
        if (args.verbose) console.log("[office3d-gateway] Client connected (hello-ok)");
        send({
          type: "res",
          id,
          ok: true,
          payload: {
            type: "hello-ok",
            protocol: 3,
            adapterType: "demo",
            features: {
              methods: [
                "agents.list", "sessions.list", "sessions.preview", "sessions.patch",
                "sessions.reset", "chat.send", "chat.abort", "chat.history",
                "agent.wait", "status", "config.get", "agents.files.get",
                "agents.files.set", "exec.approvals.get", "wake", "skills.status",
                "models.list", "cron.list",
              ],
              events: ["agent", "chat", "presence", "heartbeat"],
            },
            snapshot: {
              health: {
                agents: [...agents.values()].map((a) => ({
                  agentId: a.id,
                  name: a.name,
                  isDefault: a.id === "pm",
                })),
                defaultAgentId: "pm",
              },
              sessionDefaults: { mainKey: MAIN_KEY },
            },
            auth: { role: "operator", scopes: ["operator.admin"] },
            policy: { tickIntervalMs: 30000 },
          },
        });
        return;
      }

      if (!connected) {
        send(resErr(id, "not_connected", "Send connect first."));
        return;
      }

      try {
        if (args.verbose) console.log(`[office3d-gateway] <- req ${method}`);
        send(await handleMethod(method, params, id, sendEventFn));
      } catch (err) {
        console.error(`[office3d-gateway] Error handling ${method}:`, err);
        send(resErr(id, "internal_error", err instanceof Error ? err.message : "Internal error"));
      }
    });

    ws.on("close", () => activeSendEventFns.delete(sendEventFn));
    ws.on("error", () => activeSendEventFns.delete(sendEventFn));
  });

  httpServer.listen(PORT, HOST, async () => {
    console.log(`[office3d-gateway] Listening on ws://${HOST}:${PORT} (4 agents: PM, Designer, Dev, Tester)`);
    if (args.replay) {
      if (args.once) {
        const waitStart = Date.now();
        while (activeSendEventFns.size === 0 && Date.now() - waitStart < 5000) {
          await new Promise((r) => setTimeout(r, 50));
        }
        await new Promise((r) => setTimeout(r, 150));
      }
      runReplayLoop(args.speed, args.once).catch((err) => {
        console.error("[replay] Error:", err);
      });
    }
  });
}

if (require.main === module) {
  startGateway();
}
