"use strict";

const assert = require("assert");
const path = require("path");
const { spawn } = require("child_process");

const CLAW3D_DIR = process.env.CLAW3D_DIR || "D:\\Projects\\claw3d-demo";
const WebSocket = require(require.resolve("ws", {
  paths: [path.join(CLAW3D_DIR, "node_modules"), __dirname],
}));

async function main() {
  const port = "18799";
  const gw = spawn(
    process.execPath,
    [path.join(__dirname, "gateway.js"), "--replay", "--speed", "10", "--once"],
    {
      env: { ...process.env, GATEWAY_PORT: port, CLAW3D_DIR },
      stdio: ["ignore", "pipe", "pipe"],
    }
  );

  let ready = false;
  gw.stdout.on("data", (d) => {
    const s = d.toString();
    if (s.includes("Listening on")) ready = true;
  });

  for (let i = 0; i < 40 && !ready; i++) {
    await new Promise((r) => setTimeout(r, 100));
  }
  assert(ready, "Gateway did not start in time");

  const ws = new WebSocket(`ws://127.0.0.1:${port}`);
  const agentEvents = [];
  const chatFinals = [];
  let connected = false;
  let agentsPayload = null;

  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("WebSocket test timeout")), 15000);

    ws.on("message", (raw) => {
      const frame = JSON.parse(raw.toString("utf8"));
      if (frame.type === "event" && frame.event === "connect.challenge") {
        ws.send(JSON.stringify({ type: "req", id: "req-connect", method: "connect", params: {} }));
      } else if (frame.type === "res" && frame.id === "req-connect") {
        assert.strictEqual(frame.ok, true);
        connected = true;
        ws.send(JSON.stringify({ type: "req", id: "req-agents", method: "agents.list", params: {} }));
        ws.send(
          JSON.stringify({
            type: "req",
            id: "req-chat",
            method: "chat.send",
            params: { sessionKey: "agent:pm:main", message: "Xin chao PM" },
          })
        );
      } else if (frame.type === "res" && frame.id === "req-agents") {
        assert.strictEqual(frame.ok, true);
        agentsPayload = frame.payload;
      } else if (frame.type === "res" && frame.id === "req-chat") {
        assert.strictEqual(frame.ok, true);
        assert.strictEqual(frame.payload.status, "started");
      } else if (frame.type === "event" && frame.event === "agent") {
        const p = frame.payload || {};
        const st = p.data && p.data.state;
        if (p.agentId && st) {
          agentEvents.push(`${p.agentId}:${st}`);
        }
        if (agentEvents.length >= 13) {
          clearTimeout(timer);
          resolve();
        }
      } else if (frame.type === "event" && frame.event === "chat" && frame.payload?.state === "final") {
        chatFinals.push(frame.payload);
      }
    });

    ws.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });

  ws.close();
  gw.kill();

  assert.strictEqual(connected, true);
  assert(agentsPayload && Array.isArray(agentsPayload.agents));
  assert.strictEqual(agentsPayload.agents.length, 4);
  const roles = agentsPayload.agents.map((a) => `${a.id}:${a.role}`);
  assert.deepStrictEqual(roles, [
    "pm:Product Manager",
    "designer:UI/UX Designer",
    "dev:Developer",
    "tester:QA Tester",
  ]);

  assert.deepStrictEqual(agentEvents, [
    "pm:working",
    "pm:idle",
    "designer:working",
    "designer:idle",
    "dev:working",
    "dev:idle",
    "tester:working",
    "tester:error",
    "tester:idle",
    "dev:working",
    "dev:idle",
    "tester:working",
    "tester:idle",
  ]);
  assert(chatFinals.length >= 1, "Expected at least 1 chat final response");

  console.log("WebSocket gateway test PASSED! Agents:", roles.join(", "));
  console.log("Replay sequence:", agentEvents.join(" -> "));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
