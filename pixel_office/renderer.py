"""Trình dựng HTML văn phòng pixel 2D tự chứa (bố cục 2 phòng: Work Room + Lounge/Meeting)."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from config import mask_secrets
from pixel_office.chatter import load_chatter_bank

VALID_STAGES = {"pm", "designer", "dev", "tester", "all"}
VALID_EVENT_TYPES = {"run_start", "stage_start", "stage_end", "tester_fail", "fix_round", "tester_pass", "run_end"}
THEME_COLORS = {
    "blue": "#2563eb",
    "green": "#15803d",
    "purple": "#7c3aed",
    "orange": "#c2410c",
}
BASE_DIR = Path(__file__).resolve().parent
DEMO_JSON_PATH = BASE_DIR / "replay_demo.json"
COMPILED_DIR = BASE_DIR / "assets" / "compiled"


def load_demo_timeline() -> list[dict[str, Any]]:
    """Đọc kịch bản mẫu từ pixel_office/replay_demo.json."""
    raw = json.loads(DEMO_JSON_PATH.read_text(encoding="utf-8"))
    return validate_timeline(raw)


def validate_timeline(timeline: Any) -> list[dict[str, Any]]:
    """Kiểm tra định dạng timeline sự kiện; báo lỗi rõ ràng nếu sai."""
    if not isinstance(timeline, list) or len(timeline) == 0:
        raise ValueError("Timeline không hợp lệ: phải là danh sách (list) có ít nhất 1 sự kiện.")

    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(timeline, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Sự kiện thứ {idx} không phải object JSON.")
        t_val = item.get("t")
        if not isinstance(t_val, (int, float)) or isinstance(t_val, bool) or t_val < 0:
            raise ValueError(f"Sự kiện thứ {idx}: trường 't' phải là số >= 0.")
        stage = str(item.get("stage", "")).strip().lower()
        if stage not in VALID_STAGES:
            raise ValueError(f"Sự kiện thứ {idx}: 'stage' không hợp lệ ({stage}).")
        ev_type = str(item.get("type", "")).strip().lower()
        if ev_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Sự kiện thứ {idx}: 'type' không hợp lệ ({ev_type}).")
        msg = mask_secrets(str(item.get("message", "")).strip())
        if len(msg) > 80:
            msg = msg[:77] + "..."
        reqs = item.get("requests", 0)
        toks = item.get("tokens", 0)
        if not isinstance(reqs, int) or isinstance(reqs, bool) or reqs < 0:
            raise ValueError(f"Sự kiện thứ {idx}: 'requests' phải là số nguyên >= 0.")
        if not isinstance(toks, int) or isinstance(toks, bool) or toks < 0:
            raise ValueError(f"Sự kiện thứ {idx}: 'tokens' phải là số nguyên >= 0.")
        ev_out: dict[str, Any] = {
            "t": float(t_val),
            "stage": stage,
            "type": ev_type,
            "message": msg,
            "requests": reqs,
            "tokens": toks,
        }
        if item.get("run_id") is not None:
            ev_out["run_id"] = str(item["run_id"])[:32]
        if item.get("fix_round") is not None:
            ev_out["fix_round"] = int(item["fix_round"])
        if item.get("final_status") is not None:
            ev_out["final_status"] = mask_secrets(str(item["final_status"]))[:48]
        if item.get("theme") is not None:
            ev_out["theme"] = str(item["theme"]).strip().lower()
        cleaned.append(ev_out)
    cleaned.sort(key=lambda x: x["t"])
    return cleaned


def _safe_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _load_compiled_sprites() -> dict[str, str]:
    """Đọc các sprite PNG đã biên dịch thành data:image/png;base64 (không phụ thuộc mạng)."""
    sprites: dict[str, str] = {}
    if not COMPILED_DIR.exists():
        return sprites
    for png_path in sorted(COMPILED_DIR.glob("*.png")):
        b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
        sprites[png_path.stem] = f"data:image/png;base64,{b64}"
    return sprites


def render_office_html(timeline: list[dict[str, Any]], options: dict[str, Any] | None = None) -> str:
    """Sinh chuỗi HTML tự chứa cho văn phòng pixel 2D (24x14 ô, 2 phòng + cửa thông)."""
    opts = options or {}
    if opts.get("mode") == "ambient" and (timeline is None or len(timeline) == 0):
        events = []
    else:
        events = validate_timeline(timeline)
    project_name = mask_secrets(str(opts.get("project_name") or "demo-studio"))[:28]
    theme_name = str(opts.get("theme") or "blue").strip().lower()
    if theme_name not in THEME_COLORS:
        theme_name = "blue"
    theme_hex = THEME_COLORS[theme_name]
    autoplay = bool(opts.get("autoplay", True))
    init_speed = float(opts.get("speed", 1.0))
    if init_speed not in (0.5, 1.0, 2.0):
        init_speed = 1.0

    env_no_assets = os.environ.get("PIXEL_OFFICE_NO_ASSETS", "").strip().lower() in ("1", "true", "yes")
    use_assets = bool(opts.get("use_assets", True)) and not env_no_assets
    sprites = _load_compiled_sprites() if use_assets else {}
    required_sprites = {"pm", "designer", "dev", "tester", "pl_desk", "mo_chair_office_up", "pi_round_table"}
    missing_assets = not required_sprites.issubset(sprites.keys())
    fallback_badge_html = (
        '<span class="pill" id="hud-fallback" style="color:#fbbf24;border-color:#ca8a04">'
        'đang dùng hình vẽ đơn giản (thiếu sprite)</span>'
        if missing_assets else ""
    )

    live_port = opts.get("live_port")
    if live_port is not None:
        live_port = int(live_port)
    live_token = str(opts.get("live_token") or "")
    live_mode = bool(opts.get("live_mode", bool(live_port)))
    live_run_id = str(opts.get("live_run_id") or "")
    resume = bool(opts.get("resume", False))
    mode = str(opts.get("mode") or ("live" if live_mode else "demo")).strip().lower()
    if mode not in ("ambient", "demo", "live", "replay"):
        mode = "ambient"
    seed = opts.get("seed")
    if seed is not None:
        seed = int(seed)
    ambient_scale = float(opts.get("ambient_scale", 1.0))
    if ambient_scale <= 0:
        ambient_scale = 1.0
    debug_mode = bool(opts.get("debug", False))
    chatter_bank = load_chatter_bank()

    payload_json = _safe_json({
        "events": events,
        "projectName": project_name,
        "themeName": theme_name,
        "themeColor": theme_hex,
        "themeMap": THEME_COLORS,
        "autoplay": autoplay,
        "speed": init_speed,
        "missingAssets": missing_assets,
        "livePort": live_port,
        "liveToken": live_token,
        "liveMode": live_mode,
        "liveRunId": live_run_id,
        "resume": resume,
        "mode": mode,
        "seed": seed,
        "ambientScale": ambient_scale,
        "debug": debug_mode,
        "chatter": chatter_bank,
        "sprites": sprites,
    })

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Văn phòng Pixel 2D — AI Software Studio</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 8px;
    background: #0f141e;
    color: #f1f5f9;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }}
  .office-wrap {{
    max-width: 1120px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
  }}
  .controls {{
    width: 100%;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: #1b2232;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
  }}
  .btn-group {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }}
  button, select {{
    background: #2b354b;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 13px;
    cursor: pointer;
    min-height: 32px;
  }}
  button:hover {{ background: #3b4764; }}
  button.primary {{ background: {theme_hex}; border-color: {theme_hex}; font-weight: 600; }}
  .wall-hud {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    color: #cbd5e1;
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    background: #0f172a;
    border: 1px solid #334155;
    padding: 3px 8px;
    border-radius: 999px;
    font-weight: 600;
  }}
  .swatch {{
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: {theme_hex};
    display: inline-block;
  }}
  .stage-box {{
    width: 100%;
    display: flex;
    justify-content: center;
    background: #0b0f17;
    border: 2px solid #2b354b;
    border-radius: 10px;
    padding: 8px;
    overflow: hidden;
  }}
  .viewport {{
    position: relative;
    display: inline-block;
    line-height: 0;
  }}
  canvas {{
    display: block;
    image-rendering: pixelated;
    image-rendering: crisp-edges;
    border-radius: 4px;
  }}
  .overlay {{
    position: absolute;
    inset: 0;
    pointer-events: none;
    overflow: hidden;
  }}
  .agent-tag {{
    position: absolute;
    transform: translate(-50%, 0);
    background: rgba(15, 23, 42, 0.9);
    color: #f8fafc;
    border: 1px solid rgba(148, 163, 184, 0.5);
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 700;
    line-height: 1.3;
    white-space: nowrap;
  }}
  .bubble {{
    position: absolute;
    transform: translate(-50%, -100%);
    background: #ffffff;
    color: #0f172a;
    border: 2px solid #1e293b;
    border-radius: 8px;
    padding: 4px 8px;
    font-size: 11px;
    font-weight: 600;
    line-height: 1.3;
    max-width: 195px;
    white-space: normal;
    text-align: center;
    box-shadow: 0 3px 8px rgba(0, 0, 0, 0.35);
  }}
  .bubble.error {{ background: #fef2f2; color: #991b1b; border-color: #dc2626; }}
  .bubble.done {{ background: #f0fdf4; color: #166534; border-color: #16a34a; }}
  .bubble.waiting {{ background: #fefce8; color: #854d0e; border-color: #ca8a04; }}
  .status-line {{
    width: 100%;
    background: #1b2232;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
    color: #e2e8f0;
  }}
</style>
</head>
<body>
<div class="office-wrap" id="office-wrap">
  <div class="controls">
    <div class="btn-group">
      <button id="btn-play" class="primary" type="button">Dừng</button>
      <button id="btn-replay" type="button">Phát lại</button>
      <label for="sel-speed">Tốc độ:</label>
      <select id="sel-speed">
        <option value="0.5">0.5x</option>
        <option value="1" selected>1x</option>
        <option value="2">2x</option>
      </select>
      <button id="btn-toggle-chatter" type="button" aria-pressed="true">Hội thoại: Bật</button>
      <button id="btn-toggle-roam" type="button" aria-pressed="true">Đi lại tự nhiên: Bật</button>
    </div>
    <div class="wall-hud">
      <span class="pill" id="hud-mode" style="background:#1e3a8a;border-color:#3b82f6;color:#eff6ff">SỐNG TỰ NHIÊN</span>
      <span class="pill"><span class="swatch"></span><span id="hud-proj">{project_name}</span></span>
      <span class="pill" id="hud-stage">STAGE: RẢNH</span>
      <span class="pill" id="hud-stats">REQ: 0 | TOK: 0</span>
      <span class="pill" id="hud-time">0.0s / 0.0s</span>
      <span class="pill" id="hud-lag" style="display:none;color:#fde047;border-color:#ca8a04"></span>
      {fallback_badge_html}
    </div>
  </div>

  <div class="stage-box" id="stage-box">
    <div class="viewport" id="viewport">
      <canvas id="office-canvas" width="448" height="240"></canvas>
      <div class="overlay" id="overlay"></div>
    </div>
  </div>

  <div class="status-line" id="status-line">Đang khởi tạo văn phòng pixel...</div>
</div>

<script>
(() => {{
  const DATA = {payload_json};
  const COLS = 28, ROWS = 15, TILE = 16;
  const W = COLS * TILE, H = ROWS * TILE;
  const canvas = document.getElementById("office-canvas");
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  const stageBox = document.getElementById("stage-box");
  const overlay = document.getElementById("overlay");
  const btnPlay = document.getElementById("btn-play");
  const btnReplay = document.getElementById("btn-replay");
  const selSpeed = document.getElementById("sel-speed");
  const btnToggleChatter = document.getElementById("btn-toggle-chatter");
  const btnToggleRoam = document.getElementById("btn-toggle-roam");
  const hudMode = document.getElementById("hud-mode");
  const hudProj = document.getElementById("hud-proj");
  const hudTime = document.getElementById("hud-time");
  const hudStage = document.getElementById("hud-stage");
  const hudStats = document.getElementById("hud-stats");
  const hudLag = document.getElementById("hud-lag");
  const statusLine = document.getElementById("status-line");

  const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let playing = DATA.autoplay;
  let speed = DATA.speed;
  let chatterEnabled = true;
  let roamEnabled = true;
  let debugEnabled = Boolean(DATA.debug || (typeof location !== "undefined" && new URLSearchParams(location.search).get("debug") === "1"));
  window.addEventListener("keydown", (e) => {{
    if (e.key === "d" || e.key === "D") {{
      debugEnabled = !debugEnabled;
      drawScene(performance.now());
    }}
  }});
  let currentMode = DATA.mode || (DATA.liveMode ? "live" : "demo");
  const ambientScale = Math.max(0.05, Number(DATA.ambientScale || 1.0));
  selSpeed.value = String(speed === 1 ? 1 : speed);
  btnPlay.textContent = playing ? "Dừng" : "Phát";

  function setModeBadge(m) {{
    currentMode = m || "ambient";
    const labels = {{
      ambient: ["SỐNG TỰ NHIÊN", "#1e3a8a", "#3b82f6"],
      demo: ["KỊCH BẢN MẪU", "#78350f", "#f59e0b"],
      live: ["LƯỢT THẬT", "#14532d", "#22c55e"],
      replay: ["XEM LẠI", "#4c1d95", "#a78bfa"],
    }};
    const [txt, bg, bd] = labels[currentMode] || labels.ambient;
    if (hudMode) {{
      hudMode.textContent = txt;
      hudMode.style.background = bg;
      hudMode.style.borderColor = bd;
    }}
  }}
  setModeBadge(currentMode);

  // Bộ sinh số ngẫu nhiên có hạt giống (mulberry32)
  function mulberry32(a) {{
    let t = a >>> 0;
    return function() {{
      t |= 0; t = (t + 0x6D2B79F5) | 0;
      let r = Math.imul(t ^ (t >>> 15), 1 | t);
      r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
      return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
    }};
  }}
  const rng = mulberry32(DATA.seed != null ? Number(DATA.seed) : ((Date.now() ^ 0x9e3779b9) >>> 0));
  const randRange = (lo, hi) => lo + rng() * (hi - lo);

  const imgs = {{}};
  for (const [key, src] of Object.entries(DATA.sprites || {{}})) {{
    const im = new Image();
    im.onload = () => drawScene(performance.now());
    im.src = src;
    imgs[key] = im;
  }}

  function resizeCanvas() {{
    const avail = Math.max(320, stageBox.clientWidth - 20);
    if (avail < W) {{
      canvas.style.width = avail + "px";
      canvas.style.height = Math.round(H * (avail / W)) + "px";
    }} else {{
      const s = Math.max(1, Math.min(2, Math.floor(avail / W)));
      const targetW = Math.min(avail, W * 2.2);
      const wPx = avail >= W * 2 ? W * s : Math.round(targetW);
      canvas.style.width = wPx + "px";
      canvas.style.height = Math.round(H * (wPx / W)) + "px";
    }}
  }}
  window.addEventListener("resize", resizeCanvas);
  resizeCanvas();

  // Bản đồ vật cản (28x15): chia 2 phòng qua tường x=16, chừa cửa thông rộng y=6..9
  const solid = Array.from({{ length: ROWS }}, () => Array(COLS).fill(0));
  for (let x = 0; x < COLS; x++) {{ solid[0][x] = 1; solid[1][x] = 1; solid[2][x] = 1; solid[14][x] = 1; }}
  for (let y = 0; y < ROWS; y++) {{
    solid[y][0] = 1;
    solid[y][27] = 1;
    if (y < 6 || y > 9) solid[y][16] = 1;
  }}

  // === DỮ LIỆU VẬT THỂ & CHỖ NGỒI (NGUỒN DUY NHẤT) ===
  const FURNITURE = [
    {{ id: "sofa",         kind: "sofa",         footprint: [1, 4, 4, 2],  pad: 3, zBaseY: 6 * TILE - 1 }},
    {{ id: "pm_desk",      kind: "pm_desk",      footprint: [11, 5, 3, 1], pad: 3, zBaseY: 5 * TILE + 15 }},
    {{ id: "pm_trash",     kind: "trash",        footprint: [10, 5, 1, 1], pad: 1, zBaseY: 5 * TILE + 18, x: 10 * TILE + 2, y: 5 * TILE + 6 }},
    {{ id: "desk_des",     kind: "staff_desk",   footprint: [2, 9, 2, 1],  pad: 3, zBaseY: 10 * TILE + 2, idx: 0 }},
    {{ id: "desk_dev",     kind: "staff_desk",   footprint: [6, 9, 2, 1],  pad: 3, zBaseY: 10 * TILE + 2, idx: 1 }},
    {{ id: "desk_tst",     kind: "staff_desk",   footprint: [10, 9, 2, 1], pad: 3, zBaseY: 10 * TILE + 2, idx: 2 }},
    {{ id: "cabinet",      kind: "cabinet",      footprint: [1, 11, 1, 3], pad: 2, zBaseY: 13 * TILE + 8 }},
    {{ id: "left_trash",   kind: "trash",        footprint: [2, 12, 1, 1], pad: 1, zBaseY: 13 * TILE + 8, x: 2 * TILE + 4, y: 12 * TILE + 12 }},
    {{ id: "plant_work",   kind: "plant_big",    footprint: [14, 12, 1, 1],pad: 2, zBaseY: 13 * TILE, x: 14 * TILE, y: 11 * TILE + 8 }},
    {{ id: "meet_table",   kind: "meet_table",   footprint: [20, 6, 3, 2], pad: 3, zBaseY: 8 * TILE + 6 }},
    {{ id: "water_disp",   kind: "water_disp",   footprint: [25, 3, 2, 2], pad: 2, zBaseY: 4 * TILE + 10 }},
    {{ id: "plant_meet",   kind: "plant_big",    footprint: [25, 12, 2, 1],pad: 2, zBaseY: 13 * TILE, x: 25 * TILE + 6, y: 11 * TILE + 8 }},
    {{ id: "meet_trash",   kind: "trash",        footprint: [24, 12, 1, 1],pad: 1, zBaseY: 13 * TILE + 6, x: 24 * TILE + 6, y: 12 * TILE + 10 }},
  ];

  const SEATS = {{
    pm_desk:      {{ id: "pm_desk",      chairTile: [12, 4],  approach: [11, 4],  seatPx: [12 * TILE, 4 * TILE + 4],      dir: "down",  sinkPx: 3, cropH: 27, cx: 12 * TILE + 1, cy: 3 * TILE + 12, w: 14, h: 21, img: "mo_chair_office_down",  backClipH: 0 }},
    designer_desk:{{ id: "designer_desk",chairTile: [3, 10],  approach: [4, 10],  seatPx: [3 * TILE, 10 * TILE + 1],      dir: "up",    sinkPx: 2, cropH: 28, cx: 3 * TILE + 1,  cy: 10 * TILE + 1, w: 14, h: 17, img: "mo_chair_office_up",    backClipH: 13 }},
    dev_desk:     {{ id: "dev_desk",     chairTile: [7, 10],  approach: [8, 10],  seatPx: [7 * TILE, 10 * TILE + 1],      dir: "up",    sinkPx: 2, cropH: 28, cx: 7 * TILE + 1,  cy: 10 * TILE + 1, w: 14, h: 17, img: "mo_chair_office_up",    backClipH: 13 }},
    tester_desk:  {{ id: "tester_desk",  chairTile: [11, 10], approach: [12, 10], seatPx: [11 * TILE, 10 * TILE + 1],     dir: "up",    sinkPx: 2, cropH: 28, cx: 11 * TILE + 1, cy: 10 * TILE + 1, w: 14, h: 17, img: "mo_chair_office_up",    backClipH: 13 }},
    meet_pm:      {{ id: "meet_pm",      chairTile: [21, 5],  approach: [21, 4],  seatPx: [21 * TILE, 5 * TILE + 1],      dir: "down",  sinkPx: 3, cropH: 27, cx: 21 * TILE + 1, cy: 4 * TILE + 14, w: 14, h: 21, img: "mo_chair_office_down",  backClipH: 0 }},
    meet_designer:{{ id: "meet_designer",chairTile: [23, 6],  approach: [24, 6],  seatPx: [23 * TILE - 2, 6 * TILE + 4],  dir: "left",  sinkPx: 3, cropH: 27, cx: 23 * TILE + 4, cy: 6 * TILE + 6,  w: 14, h: 17, img: "mo_chair_office_left",  backClipH: 0 }},
    meet_dev:     {{ id: "meet_dev",     chairTile: [21, 9],  approach: [21, 10], seatPx: [21 * TILE, 8 * TILE + 12],     dir: "up",    sinkPx: 2, cropH: 28, cx: 21 * TILE + 1, cy: 8 * TILE + 12, w: 14, h: 17, img: "mo_chair_office_up",    backClipH: 13 }},
    meet_tester:  {{ id: "meet_tester",  chairTile: [19, 6],  approach: [18, 6],  seatPx: [19 * TILE + 4, 6 * TILE + 4],  dir: "right", sinkPx: 3, cropH: 27, cx: 19 * TILE + 2, cy: 6 * TILE + 6,  w: 14, h: 17, img: "mo_chair_office_right", backClipH: 0 }},
  }};

  for (const f of FURNITURE) {{
    const [bx, by, bw, bh] = f.footprint;
    for (let dy = 0; dy < bh; dy++) {{
      for (let dx = 0; dx < bw; dx++) {{
        if (by + dy < ROWS && bx + dx < COLS) solid[by + dy][bx + dx] = 1;
      }}
    }}
  }}
  for (const s of Object.values(SEATS)) {{
    const [cx, cy] = s.chairTile;
    if (cy < ROWS && cx < COLS) solid[cy][cx] = 1;
  }}

  function getFootbox(px, py) {{
    // Hộp chân 10x4 px nằm gọn trong ô (cách biên X 3px, biên dưới 1px) để không kẹt ở ô đi được
    return [px + 3, py + 11, px + 13, py + 15];
  }}

  function collidesFurniture(px, py) {{
    const [ax1, ay1, ax2, ay2] = getFootbox(px, py);
    for (const f of FURNITURE) {{
      const [bx, by, bw, bh] = f.footprint;
      const p = Math.min(2, f.pad || 0);
      const fx1 = bx * TILE - p, fy1 = by * TILE;
      const fx2 = (bx + bw) * TILE + p, fy2 = (by + bh) * TILE + Math.min(2, p);
      if (ax1 < fx2 && ax2 > fx1 && ay1 < fy2 && ay2 > fy1) return f.id;
    }}
    return null;
  }}

  function collidesOtherAgent(selfAg, px, py) {{
    const [ax1, ay1, ax2, ay2] = getFootbox(px, py);
    for (const other of Object.values(state.agents)) {{
      if (other.id === selfAg.id || other.seatPhase !== "none") continue;
      const [bx1, by1, bx2, by2] = getFootbox(other.px, other.py);
      if (ax1 < bx2 && ax2 > bx1 && ay1 < by2 && ay2 > by1) return other.id;
    }}
    return null;
  }}

  function isAdjacentToSolid(x, y) {{
    for (const [dx, dy] of [[1,0],[-1,0],[0,1],[0,-1]]) {{
      const nx = x + dx, ny = y + dy;
      if (nx < 0 || nx >= COLS || ny < 0 || ny >= ROWS || solid[ny][nx]) return true;
    }}
    return false;
  }}

  function isOccupiedByOther(x, y, selfId) {{
    for (const other of Object.values(state.agents)) {{
      if (other.id === selfId) continue;
      if (other.gx === x && other.gy === y) return true;
      if (other.path && other.path.length > 0) {{
        const dest = other.path[other.path.length - 1];
        if (dest[0] === x && dest[1] === y) return true;
      }}
    }}
    return false;
  }}

  function bfsPath(sx, sy, tx, ty, selfId, avoidOthers) {{
    if (sx === tx && sy === ty) return [];
    const key = (x, y) => x + "," + y;
    const dirs = [[1,0],[-1,0],[0,1],[0,-1]];
    const distMap = new Map();
    const prev = new Map();
    const q = [[sx, sy, 0, 0, 0]];
    distMap.set(key(sx, sy), 0);
    prev.set(key(sx, sy), null);
    while (q.length > 0) {{
      q.sort((a, b) => a[4] - b[4]);
      const [cx, cy, ldx, ldy, cost] = q.shift();
      if (cost > (distMap.get(key(cx, cy)) ?? Infinity)) continue;
      if (cx === tx && cy === ty) {{
        const path = [];
        let cur = key(tx, ty);
        while (cur && cur !== key(sx, sy)) {{
          const [px, py] = cur.split(",").map(Number);
          path.unshift([px, py]);
          cur = prev.get(cur);
        }}
        return path;
      }}
      for (const [dx, dy] of dirs) {{
        const nx = cx + dx, ny = cy + dy;
        if (nx < 1 || nx >= COLS - 1 || ny < 3 || ny >= ROWS - 1) continue;
        if (solid[ny][nx]) continue;
        if (avoidOthers && !(nx === tx && ny === ty) && isOccupiedByOther(nx, ny, selfId)) continue;
        const turnPenalty = (ldx !== 0 || ldy !== 0) && (dx !== ldx || dy !== ldy) ? 2 : 0;
        const wallPenalty = !(nx === tx && ny === ty) && isAdjacentToSolid(nx, ny) ? 15 : 0;
        const nCost = cost + 100 + turnPenalty + wallPenalty;
        const nk = key(nx, ny);
        if (nCost < (distMap.get(nk) ?? Infinity)) {{
          distMap.set(nk, nCost);
          prev.set(nk, key(cx, cy));
          q.push([nx, ny, dx, dy, nCost]);
        }}
      }}
    }}
    if (avoidOthers) return bfsPath(sx, sy, tx, ty, selfId, false);
    return [];
  }}

  const AGENTS = {{
    pm:       {{ id: "pm",       label: "PM",       deskSeat: "pm_desk",       loungeSeat: "meet_pm",       desk: [12, 4],  workDir: "down", lounge: [21, 5], meetDir: "down",  handoff: [4, 10] }},
    designer: {{ id: "designer", label: "Designer", deskSeat: "designer_desk", loungeSeat: "meet_designer", desk: [3, 10],  workDir: "up",   lounge: [23, 6], meetDir: "left",  handoff: [5, 10] }},
    dev:      {{ id: "dev",      label: "Dev",      deskSeat: "dev_desk",      loungeSeat: "meet_dev",      desk: [7, 10],  workDir: "up",   lounge: [21, 9], meetDir: "up",    handoff: [9, 10] }},
    tester:   {{ id: "tester",   label: "Tester",   deskSeat: "tester_desk",   loungeSeat: "meet_tester",   desk: [11, 10], workDir: "up",   lounge: [19, 6], meetDir: "right", handoff: [8, 10] }},
  }};

  const state = {{
    simTime: 0,
    ambientTime: 0,
    evIndex: 0,
    currentStage: "RẢNH",
    requests: 0,
    tokens: 0,
    latestRequests: 0,
    latestTokens: 0,
    realRunEnded: false,
    realFinalStatus: "",
    runActive: false,
    presQueue: [],
    activeCue: null,
    lastContext: "startup",
    lastFixRound: 0,
    lastRequests: 0,
    lastSummary: "",
    activeConvos: [],
    pairCooldowns: {{}},
    nextConvoAt: 2.5 * ambientScale,
    celebrateUntil: 0,
    agents: {{}},
  }};

  const SCENIC_POIS = [
    {{ target: [24, 4], dir: "right", status: "idle", bubble: "Uống nước...", weight: 2 }},
    {{ target: [2, 6],  dir: "up",    status: "idle", bubble: "Nghỉ sofa chút...", weight: 2 }},
    {{ target: [5, 3],  dir: "up",    status: "idle", bubble: "Đọc tài liệu...", weight: 2 }},
    {{ target: [21, 3], dir: "up",    status: "idle", bubble: "Xem bảng trắng...", weight: 2 }},
    {{ target: [2, 12], dir: "left",  status: "idle", bubble: "Kiểm tra máy in...", weight: 1 }},
    {{ target: [13, 12],dir: "right", status: "idle", bubble: "Ngắm cây xanh...", weight: 1 }},
  ];

  function truncateWords(str, maxLen) {{
    let s = String(str || "").trim();
    if (s.length <= maxLen) return s;
    let cut = s.slice(0, maxLen - 1);
    const sp = cut.lastIndexOf(" ");
    if (sp > 4) cut = cut.slice(0, sp);
    return cut.replace(/[ ,.;:]+$/, "") + "…";
  }}

  function fmtChatter(tpl) {{
    let s = String(tpl || "")
      .replace(/\\{{fix_round\\}}/g, String(state.lastFixRound || 0))
      .replace(/\\{{requests\\}}/g, String(state.lastRequests || 0));
    return truncateWords(s, 40);
  }}

  function pickWeightedActivity(ag) {{
    const r = rng();
    if (r < 0.32) {{
      return {{ seatId: AGENTS[ag.id].deskSeat, status: "working", bubble: "" }};
    }}
    if (r < 0.78) {{
      const totalW = SCENIC_POIS.reduce((a, p) => a + p.weight, 0);
      let pick = rng() * totalW;
      for (const poi of SCENIC_POIS) {{
        pick -= poi.weight;
        if (pick <= 0) return {{ ...poi }};
      }}
      return {{ ...SCENIC_POIS[0] }};
    }}
    for (let k = 0; k < 12; k++) {{
      const rx = 1 + Math.floor(rng() * (COLS - 2));
      const ry = 3 + Math.floor(rng() * (ROWS - 4));
      if (!solid[ry][rx] && !isOccupiedByOther(rx, ry, ag.id)) {{
        return {{ target: [rx, ry], dir: ["down","up","left","right"][Math.floor(rng()*4)], status: "idle", bubble: "" }};
      }}
    }}
    return {{ target: AGENTS[ag.id].lounge, dir: AGENTS[ag.id].meetDir, status: "idle", bubble: "" }};
  }}

  function canonicalPair(a, b) {{
    const ord = {{ pm: 0, designer: 1, dev: 2, tester: 3 }};
    return (ord[a] ?? 9) <= (ord[b] ?? 9) ? `${{a}}_${{b}}` : `${{b}}_${{a}}`;
  }}

  function cancelConvo(convoId, interruptingId) {{
    const idx = state.activeConvos.findIndex(c => c.id === convoId);
    if (idx === -1) return;
    const cv = state.activeConvos[idx];
    state.activeConvos.splice(idx, 1);
    for (const pid of [cv.a, cv.b]) {{
      const pag = state.agents[pid];
      if (!pag) continue;
      pag.convoId = null;
      if (pid !== interruptingId && !pag.busy) {{
        pag.bubble = "";
        pag.nextIdleAt = state.ambientTime + randRange(2.0, 5.0) * ambientScale;
      }}
    }}
  }}

  function findAdjacentMeetTiles(selfA, selfB) {{
    const candidates = [
      [[6, 6], [7, 6], "right", "left"],
      [[18, 6], [19, 6], "right", "left"],
      [[19, 9], [20, 9], "right", "left"],
      [[4, 7], [5, 7], "right", "left"],
      [[9, 6], [9, 7], "down", "up"],
      [[15, 7], [16, 7], "right", "left"],
    ];
    const startIdx = Math.floor(rng() * candidates.length);
    for (let i = 0; i < candidates.length; i++) {{
      const [t1, t2, d1, d2] = candidates[(startIdx + i) % candidates.length];
      if (!solid[t1[1]][t1[0]] && !solid[t2[1]][t2[0]] &&
          !isOccupiedByOther(t1[0], t1[1], selfA) && !isOccupiedByOther(t2[0], t2[1], selfB)) {{
        return [t1, t2, d1, d2];
      }}
    }}
    return null;
  }}

  function startRandomConversation() {{
    if (!chatterEnabled || !roamEnabled || reduceMotion) return;
    if (state.activeConvos.length >= 2) return;
    const free = Object.values(state.agents).filter(
      a => !a.busy && !a.convoId && a.path.length === 0 && (state.ambientTime - (a.lastTalkAt || -99)) >= 8 * ambientScale
    );
    if (free.length < 2) return;
    for (let attempt = 0; attempt < 6; attempt++) {{
      const i1 = Math.floor(rng() * free.length);
      let i2 = Math.floor(rng() * free.length);
      if (i1 === i2) continue;
      const a = free[i1], b = free[i2];
      const pk = canonicalPair(a.id, b.id);
      if ((state.pairCooldowns[pk] || -99) > state.ambientTime) continue;
      const spot = findAdjacentMeetTiles(a.id, b.id);
      if (!spot) continue;
      const [t1, t2, d1, d2] = spot;
      const bank = DATA.chatter || {{}};
      const ctxPool = (bank.contexts && (bank.contexts[state.lastContext] || bank.contexts.idle_general)) || ["Cà phê thôi!"];
      const pairPool = (bank.pairs && bank.pairs[pk]) || [];
      const pool = ctxPool.concat(pairPool);
      const turns = 2 + Math.floor(rng() * 3);
      const lines = [];
      for (let t = 0; t < turns; t++) {{
        const spk = t % 2 === 0 ? a.id : b.id;
        const src = (t % 2 === 1 && pairPool.length > 0) ? pairPool : pool;
        const raw = src[Math.floor(rng() * src.length)];
        lines.push({{ speaker: spk, text: fmtChatter(raw) }});
      }}
      const cid = "cv_" + Math.floor(rng() * 1e9);
      state.pairCooldowns[pk] = state.ambientTime + 20 * ambientScale;
      a.convoId = cid; b.convoId = cid;
      state.activeConvos.push({{
        id: cid, a: a.id, b: b.id, dirA: d1, dirB: d2,
        lines, stepIdx: 0, phase: "walking", nextLineAt: 0,
      }});
      moveTo(a, t1, "idle", d1, "", null);
      moveTo(b, t2, "idle", d2, "", null);
      return;
    }}
  }}

  const domRefs = {{}};
  for (const id of Object.keys(AGENTS)) {{
    const tag = document.createElement("div");
    tag.className = "agent-tag";
    tag.textContent = AGENTS[id].label;
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.style.display = "none";
    overlay.appendChild(tag);
    overlay.appendChild(bubble);
    domRefs[id] = {{ tag, bubble }};
  }}

  function resetSim() {{
    for (const ag of Object.values(state.agents)) {{
      if (ag.returnTimer) {{ clearTimeout(ag.returnTimer); ag.returnTimer = null; }}
    }}
    state.simTime = 0;
    state.evIndex = 0;
    state.currentStage = "RẢNH";
    state.requests = 0;
    state.tokens = 0;
    state.runActive = false;
    state.activeConvos = [];
    hudStage.textContent = "STAGE: RẢNH";
    hudStats.textContent = "REQ: 0 | TOK: 0";
    for (const [id, cfg] of Object.entries(AGENTS)) {{
      const seat0 = SEATS[cfg.loungeSeat];
      state.agents[id] = {{
        id,
        label: cfg.label,
        gx: seat0.chairTile[0],
        gy: seat0.chairTile[1],
        px: seat0.seatPx[0],
        py: seat0.seatPx[1],
        dir: seat0.dir,
        path: [],
        status: "idle",
        pendingStatus: "idle",
        endDir: seat0.dir,
        seatId: cfg.loungeSeat,
        seatPhase: "seated",
        slideFrom: null,
        slideTo: null,
        slideT: 0,
        afterUnseat: null,
        bubble: "",
        carry: null,
        afterReturn: null,
        returnTimer: null,
        busy: false,
        convoId: null,
        lastTalkAt: -99,
        stuckTime: 0,
        lastPx: seat0.seatPx[0],
        lastPy: seat0.seatPx[1],
        nextIdleAt: randRange(1.0, 4.5) * ambientScale,
      }};
    }}
    statusLine.textContent = currentMode === "ambient"
      ? "Văn phòng đang hoạt động tự nhiên. Nhập yêu cầu hoặc bấm Chạy thử."
      : "Sẵn sàng phát kịch bản văn phòng pixel.";
  }}

  function _beginWalkTo(ag, target, nextStatus, endDir, bubble, carry) {{
    const sx = Math.max(1, Math.min(COLS - 2, Math.round(ag.px / TILE)));
    const sy = Math.max(3, Math.min(ROWS - 2, Math.round(ag.py / TILE)));
    ag.gx = sx;
    ag.gy = sy;
    ag.stuckTime = 0;
    ag.path = bfsPath(sx, sy, target[0], target[1], ag.id, true);
    if (ag.path.length > 0 && ag.path[0][0] === sx && ag.path[0][1] === sy) ag.path.shift();
    ag.status = ag.path.length > 0 ? "walking" : nextStatus;
    ag.pendingStatus = nextStatus;
    ag.endDir = endDir || "down";
    if (ag.status === "walking" && ag.path.length > 0) {{
      const dx0 = ag.path[0][0] * TILE - ag.px;
      const dy0 = ag.path[0][1] * TILE - ag.py;
      ag.dir = Math.abs(dx0) >= Math.abs(dy0) ? (dx0 >= 0 ? "right" : "left") : (dy0 >= 0 ? "down" : "up");
    }} else {{
      ag.dir = ag.endDir;
    }}
    ag.bubble = bubble || "";
    ag.carry = carry || null;
  }}

  function moveTo(ag, target, nextStatus, endDir, bubble, carry) {{
    if (ag.returnTimer) {{ clearTimeout(ag.returnTimer); ag.returnTimer = null; }}
    if (reduceMotion) {{
      snapTo(ag, target, nextStatus, endDir, bubble, carry);
      return;
    }}
    if (ag.seatPhase === "unseating") {{
      ag.afterUnseat = {{ kind: "walk", target, nextStatus, endDir, bubble, carry }};
      return;
    }}
    if (ag.seatPhase === "seated" || ag.seatPhase === "sliding") {{
      const oldSeat = SEATS[ag.seatId];
      ag.seatPhase = "unseating";
      ag.slideFrom = [ag.px, ag.py];
      ag.slideTo = [oldSeat.approach[0] * TILE, oldSeat.approach[1] * TILE];
      ag.slideT = 0;
      ag.status = "walking";
      ag.bubble = bubble || "";
      ag.carry = carry || null;
      ag.afterUnseat = {{ kind: "walk", target, nextStatus, endDir, bubble, carry }};
      return;
    }}
    ag.seatId = null;
    ag.seatPhase = "none";
    ag.afterUnseat = null;
    _beginWalkTo(ag, target, nextStatus, endDir, bubble, carry);
  }}

  function moveToSeat(ag, seatId, nextStatus, bubble, carry) {{
    if (ag.returnTimer) {{ clearTimeout(ag.returnTimer); ag.returnTimer = null; }}
    const seat = SEATS[seatId];
    if (!seat) return;
    if (reduceMotion) {{
      snapToSeat(ag, seatId, nextStatus, bubble, carry);
      return;
    }}
    if (ag.seatId === seatId && ag.seatPhase === "seated") {{
      ag.status = nextStatus;
      ag.dir = seat.dir;
      ag.bubble = bubble || "";
      ag.carry = carry || null;
      return;
    }}
    if (ag.seatPhase === "unseating") {{
      ag.afterUnseat = {{ kind: "seat", seatId, nextStatus, bubble, carry }};
      return;
    }}
    if (ag.seatPhase === "seated" || ag.seatPhase === "sliding") {{
      const oldSeat = SEATS[ag.seatId];
      ag.seatPhase = "unseating";
      ag.slideFrom = [ag.px, ag.py];
      ag.slideTo = [oldSeat.approach[0] * TILE, oldSeat.approach[1] * TILE];
      ag.slideT = 0;
      ag.status = "walking";
      ag.bubble = bubble || "";
      ag.carry = carry || null;
      ag.afterUnseat = {{ kind: "seat", seatId, nextStatus, bubble, carry }};
      return;
    }}
    ag.seatId = seatId;
    ag.seatPhase = "approaching";
    ag.afterUnseat = null;
    _beginWalkTo(ag, seat.approach, "walking", seat.dir, bubble, carry);
    ag.pendingStatus = nextStatus;
  }}

  function snapTo(ag, target, nextStatus, endDir, bubble, carry) {{
    if (ag.returnTimer) {{ clearTimeout(ag.returnTimer); ag.returnTimer = null; }}
    ag.seatId = null;
    ag.seatPhase = "none";
    ag.afterUnseat = null;
    ag.gx = target[0];
    ag.gy = target[1];
    ag.px = target[0] * TILE;
    ag.py = target[1] * TILE;
    ag.path = [];
    ag.status = nextStatus;
    ag.pendingStatus = nextStatus;
    ag.dir = endDir || "down";
    ag.endDir = ag.dir;
    ag.bubble = bubble || "";
    ag.carry = carry || null;
  }}

  function snapToSeat(ag, seatId, nextStatus, bubble, carry) {{
    if (ag.returnTimer) {{ clearTimeout(ag.returnTimer); ag.returnTimer = null; }}
    const seat = SEATS[seatId];
    if (!seat) return;
    ag.seatId = seatId;
    ag.seatPhase = "seated";
    ag.afterUnseat = null;
    ag.gx = seat.chairTile[0];
    ag.gy = seat.chairTile[1];
    ag.px = seat.seatPx[0];
    ag.py = seat.seatPx[1];
    ag.path = [];
    ag.status = nextStatus;
    ag.pendingStatus = nextStatus;
    ag.dir = seat.dir;
    ag.endDir = seat.dir;
    ag.bubble = bubble || "";
    ag.carry = carry || null;
  }}

  function applyEvent(ev, instant) {{
    state.currentStage = ev.stage === "all" && ev.type === "run_start" ? "BẮT ĐẦU" : ev.stage.toUpperCase();
    state.requests = ev.requests;
    state.tokens = ev.tokens;
    hudStage.textContent = `STAGE: ${{state.currentStage}}`;
    hudStats.textContent = `REQ: ${{state.requests}} | TOK: ${{state.tokens}}`;
    statusLine.textContent = `[${{state.currentStage}}] ${{ev.message}}`;
    if (ev.theme && DATA.themeMap && DATA.themeMap[ev.theme]) {{
      const hex = DATA.themeMap[ev.theme];
      const sw = document.querySelector(".swatch");
      if (sw) sw.style.background = hex;
      btnPlay.style.background = hex;
      btnPlay.style.borderColor = hex;
    }}

    const goSeat = instant ? snapToSeat : moveToSeat;
    const order = ["pm", "designer", "dev", "tester"];
    if (ev.type === "run_start") {{
      state.runActive = true;
      state.celebrateUntil = 0;
      for (const id of order) {{
        const ag = state.agents[id];
        if (ag.convoId) cancelConvo(ag.convoId, id);
        ag.busy = false;
        ag.afterReturn = null;
        if (instant) snapToSeat(ag, AGENTS[id].loungeSeat, "idle", "", null);
      }}
    }} else if (ev.type === "stage_start" || ev.type === "fix_round") {{
      const stageKey = ev.type === "fix_round" ? "dev" : ev.stage;
      const ag = state.agents[stageKey];
      if (ag) {{
        if (ag.convoId) cancelConvo(ag.convoId, ag.id);
        ag.busy = true;
        ag.afterReturn = null;
        goSeat(ag, AGENTS[stageKey].deskSeat, "working", ev.message, null);
      }}
    }} else if (ev.type === "stage_end") {{
      const ag = state.agents[ev.stage];
      if (ag && ev.stage === "pm") {{
        ag.busy = false;
        ag.afterReturn = null;
        ag.nextIdleAt = state.simTime + 3.5;
        goSeat(ag, AGENTS.pm.deskSeat, "done", "Đã gửi spec qua máy!", null);
      }} else if (ag && ev.stage === "designer") {{
        if (instant) {{
          ag.busy = false;
          snapToSeat(ag, AGENTS.designer.loungeSeat, "done", "Xong!", null);
        }} else {{
          ag.busy = true;
          ag.afterReturn = {{ seatId: AGENTS.designer.loungeSeat, status: "done", bubble: "Xong!", doneBusy: false }};
          moveTo(ag, [4, 10], "waiting", "right", "Bàn giao design.css", "paper");
          const dev = state.agents.dev;
          if (dev && dev.status !== "working") {{
            dev.busy = true;
            dev.afterReturn = null;
            moveTo(dev, [5, 10], "waiting", "left", "Nhận design.css", null);
          }}
        }}
      }} else if (ag && ev.stage === "dev") {{
        if (instant) {{
          ag.busy = false;
          snapToSeat(ag, AGENTS.dev.loungeSeat, "done", "Xong!", null);
        }} else {{
          ag.busy = true;
          ag.afterReturn = {{ seatId: AGENTS.dev.loungeSeat, status: "done", bubble: "Xong!", doneBusy: false }};
          moveTo(ag, [9, 10], "waiting", "right", "Bàn giao mã nguồn", "paper");
          const tester = state.agents.tester;
          if (tester && tester.status !== "working") {{
            tester.busy = true;
            tester.afterReturn = null;
            moveTo(tester, [10, 10], "waiting", "left", "Nhận mã nguồn", null);
          }}
        }}
      }} else if (ag) {{
        ag.busy = false;
        ag.status = "done";
        ag.bubble = "Xong!";
        ag.nextIdleAt = state.simTime + 3.0;
      }}
    }} else if (ev.type === "tester_fail") {{
      const tester = state.agents.tester;
      const dev = state.agents.dev;
      tester.busy = true;
      dev.busy = true;
      if (instant) {{
        snapToSeat(tester, AGENTS.tester.deskSeat, "waiting", "Chờ Dev sửa...", null);
        snapToSeat(dev, AGENTS.dev.deskSeat, "waiting", "Nhận lỗi...", null);
      }} else {{
        tester.afterReturn = {{ seatId: AGENTS.tester.deskSeat, status: "waiting", bubble: "Chờ Dev sửa...", doneBusy: true }};
        moveTo(tester, [8, 10], "error", "left", ev.message, "error");
        moveToSeat(dev, AGENTS.dev.deskSeat, "waiting", "Nhận lỗi...", null);
      }}
    }} else if (ev.type === "tester_pass") {{
      for (const id of order) {{
        const ag = state.agents[id];
        ag.busy = true;
        ag.afterReturn = null;
        goSeat(ag, AGENTS[id].loungeSeat, "done", "PASS!", null);
      }}
    }} else if (ev.type === "run_end") {{
      const fs = String(ev.final_status || "PASS").trim();
      const isOk = fs.toUpperCase().indexOf("PASS") === 0;
      state.runActive = false;
      state.lastFixRound = Number(ev.fix_round || 0);
      state.lastRequests = Number(ev.requests || state.requests || 0);
      if (isOk) {{
        state.lastContext = state.lastFixRound > 0 ? "after_fix_pass" : "after_pass_r1";
      }} else if (fs.indexOf("giới hạn") !== -1) {{
        state.lastContext = "after_request_limit";
      }} else {{
        state.lastContext = "after_quota_error";
      }}
      state.lastSummary = `Lượt gần nhất: ${{fs}} · ${{state.lastRequests}} request · ${{state.simTime.toFixed(1)}}s`;
      statusLine.textContent = state.lastSummary;
      hudStage.textContent = "STAGE: RẢNH";
      state.celebrateUntil = state.ambientTime + 3.2 * ambientScale;
      for (const id of order) {{
        const ag = state.agents[id];
        if (ag.convoId) cancelConvo(ag.convoId, id);
        ag.busy = true;
        ag.afterReturn = null;
        if (isOk) {{
          goSeat(ag, AGENTS[id].loungeSeat, "done", "Hoàn tất!", null);
        }} else {{
          goSeat(ag, AGENTS[id].loungeSeat, "error", fs || "Dừng vì lỗi!", "error");
        }}
      }}
    }}
  }}

  const hasInitialTimeline = currentMode !== "ambient" && DATA.events && DATA.events.length > 0;
  let maxTime = hasInitialTimeline ? (DATA.events[DATA.events.length - 1].t + 3.0) : 0;
  resetSim();
  let liveIdx = hasInitialTimeline ? DATA.events.length : 0;
  let curRunId = DATA.liveRunId || "";
  if (DATA.liveMode && hasInitialTimeline) {{
    if (DATA.resume && DATA.events.length > 1) {{
      for (let i = 0; i < DATA.events.length - 1; i++) applyEvent(DATA.events[i], true);
      applyEvent(DATA.events[DATA.events.length - 1], false);
    }} else {{
      for (let i = 0; i < DATA.events.length; i++) applyEvent(DATA.events[i], DATA.resume);
    }}
    state.evIndex = DATA.events.length;
  }} else if (!DATA.liveMode && DATA.resume && hasInitialTimeline) {{
    for (let i = 0; i < DATA.events.length - 1; i++) applyEvent(DATA.events[i], true);
    applyEvent(DATA.events[DATA.events.length - 1], false);
    state.evIndex = DATA.events.length;
    state.simTime = DATA.events[DATA.events.length - 1].t;
  }}

  let isPageVisible = !document.hidden;
  let isInViewport = true;
  if ("IntersectionObserver" in window) {{
    const io = new IntersectionObserver(entries => {{
      for (const ent of entries) isInViewport = ent.isIntersecting;
    }}, {{ threshold: 0.05 }});
    io.observe(stageBox);
  }}
  document.addEventListener("visibilitychange", () => {{
    isPageVisible = !document.hidden;
    lastTs = performance.now();
  }});

  if (DATA.livePort) {{
    let pollInFlight = false;
    setInterval(() => {{
      if (!isPageVisible || !isInViewport || pollInFlight) return;
      pollInFlight = true;
      const url = ["ht", "tp://127.0.0.1:", DATA.livePort, "/events?since=", liveIdx, "&run_id=", encodeURIComponent(curRunId), "&token=", encodeURIComponent(DATA.liveToken || "")].join("");
      fetch(url).then(r => r.ok ? r.json() : null).then(res => {{
        if (!res) return;
        if (res.since_reset && res.run_id) {{
          curRunId = res.run_id;
          liveIdx = 0;
          DATA.events = [];
          state.simTime = 0;
          state.presQueue = [];
          state.activeCue = null;
          state.realRunEnded = false;
          state.latestRequests = 0;
          state.latestTokens = 0;
          if (res.mode) setModeBadge(res.mode);
          if (res.project_name && hudProj) hudProj.textContent = res.project_name;
          if (res.theme && DATA.themeMap && DATA.themeMap[res.theme]) {{
            const hex = DATA.themeMap[res.theme];
            const sw = document.querySelector(".swatch");
            if (sw) sw.style.background = hex;
          }}
        }}
        if (Array.isArray(res.events) && res.events.length > 0) {{
          for (const ev of res.events) {{
            DATA.events.push(ev);
            enqueueLiveEvent(ev);
            liveIdx++;
          }}
          state.evIndex = DATA.events.length;
        }}
      }}).catch(() => {{}}).finally(() => {{ pollInFlight = false; }});
    }}, 350);
  }}

  function cueDurationEst(ev) {{
    if (!ev) return 0;
    if (ev.type === "stage_start" || ev.type === "fix_round") return 4.5;
    if (ev.type === "stage_end" && (ev.stage === "designer" || ev.stage === "dev" || ev.stage === "pm")) return 3.0;
    if (ev.type === "tester_fail") return 4.5;
    if (ev.type === "tester_pass" || ev.type === "run_end") return 3.5;
    return 0.5;
  }}

  function estQueueSeconds() {{
    let tot = state.activeCue ? Math.max(0, (state.activeCue.minSec || 1.5) - (state.activeCue.elapsed || 0)) : 0;
    for (const ev of state.presQueue) tot += cueDurationEst(ev);
    return tot;
  }}

  function enqueueLiveEvent(ev) {{
    // Cập nhật ngay REQ/TOK theo sự kiện thật mới nhất
    state.latestRequests = Number(ev.requests || state.latestRequests || 0);
    state.latestTokens = Number(ev.tokens || state.latestTokens || 0);
    hudStats.textContent = `REQ: ${{state.latestRequests}} | TOK: ${{state.latestTokens}}`;
    if (ev.type === "run_end") {{
      state.realRunEnded = true;
      state.realFinalStatus = String(ev.final_status || "PASS").trim();
    }} else if (ev.type === "run_start") {{
      state.realRunEnded = false;
      state.realFinalStatus = "";
      state.runActive = true;
      state.celebrateUntil = 0;
    }}
    state.presQueue.push(ev);
  }}

  function _startCue(ev) {{
    const stageLbl = ev.stage === "all" && ev.type === "run_start" ? "BẮT ĐẦU" : ev.stage.toUpperCase();
    state.currentStage = stageLbl;
    hudStage.textContent = `STAGE: ${{stageLbl}}`;
    statusLine.textContent = `[${{stageLbl}}] ${{ev.message}}`;
    if (ev.theme && DATA.themeMap && DATA.themeMap[ev.theme]) {{
      const hex = DATA.themeMap[ev.theme];
      const sw = document.querySelector(".swatch");
      if (sw) sw.style.background = hex;
      btnPlay.style.background = hex;
      btnPlay.style.borderColor = hex;
    }}

    const order = ["pm", "designer", "dev", "tester"];
    if (ev.type === "run_start") {{
      state.runActive = true;
      state.celebrateUntil = 0;
      for (const id of order) {{
        const ag = state.agents[id];
        if (ag.convoId) cancelConvo(ag.convoId, id);
        ag.busy = false;
        ag.afterReturn = null;
      }}
      return {{ kind: "instant", ev, phase: "done", minSec: 0.1, elapsed: 0 }};
    }}
    if (ev.type === "stage_start" || ev.type === "fix_round") {{
      const stageKey = ev.type === "fix_round" ? "dev" : ev.stage;
      const ag = state.agents[stageKey];
      if (ag) {{
        if (ag.convoId) cancelConvo(ag.convoId, ag.id);
        ag.busy = true;
        ag.afterReturn = null;
        moveToSeat(ag, AGENTS[stageKey].deskSeat, "working", ev.message, null);
      }}
      return {{ kind: "stage_work", agentId: stageKey, ev, phase: "go_desk", minSec: 2.5, elapsed: 0 }};
    }}
    if (ev.type === "stage_end") {{
      const ag = state.agents[ev.stage];
      if (ev.stage === "pm" && ag) {{
        ag.busy = false;
        moveToSeat(ag, AGENTS.pm.deskSeat, "done", "Đã gửi spec qua máy!", null);
        return {{ kind: "pm_send", agentId: "pm", ev, phase: "hold", minSec: 1.5, elapsed: 0 }};
      }}
      if ((ev.stage === "designer" || ev.stage === "dev") && ag) {{
        const toId = ev.stage === "designer" ? "dev" : "tester";
        const toAg = state.agents[toId];
        const fromTile = ev.stage === "designer" ? [4, 10] : [9, 10];
        const toTile = ev.stage === "designer" ? [5, 10] : [10, 10];
        const msgFrom = ev.stage === "designer" ? "Bàn giao design.css" : "Bàn giao mã nguồn";
        const msgTo = ev.stage === "designer" ? "Nhận design.css" : "Nhận mã nguồn";
        ag.busy = true;
        ag.afterReturn = null;
        moveTo(ag, fromTile, "waiting", "right", msgFrom, "paper");
        if (toAg) {{
          toAg.busy = true;
          toAg.afterReturn = null;
          moveTo(toAg, toTile, "waiting", "left", msgTo, null);
        }}
        return {{
          kind: "handoff",
          fromId: ev.stage,
          toId,
          afterSeat: AGENTS[ev.stage].loungeSeat,
          ev,
          phase: "walk",
          minSec: 1.5,
          elapsed: 0,
        }};
      }}
      if (ag) {{
        ag.busy = false;
        ag.status = "done";
        ag.bubble = "Xong!";
      }}
      return {{ kind: "brief", ev, phase: "hold", minSec: 0.4, elapsed: 0 }};
    }}
    if (ev.type === "tester_fail") {{
      const tester = state.agents.tester;
      const dev = state.agents.dev;
      tester.busy = true;
      dev.busy = true;
      tester.afterReturn = null;
      dev.afterReturn = null;
      moveTo(tester, [8, 10], "error", "left", ev.message, "error");
      moveToSeat(dev, AGENTS.dev.deskSeat, "waiting", "Nhận lỗi...", null);
      return {{ kind: "tester_fail", ev, phase: "walk", minSec: 3.0, elapsed: 0 }};
    }}
    if (ev.type === "tester_pass") {{
      for (const id of order) {{
        const ag = state.agents[id];
        ag.busy = true;
        ag.afterReturn = null;
        moveToSeat(ag, AGENTS[id].loungeSeat, "done", "PASS!", null);
      }}
      return {{ kind: "group_seat", isOk: true, ev, phase: "walk", minSec: 2.5, elapsed: 0 }};
    }}
    if (ev.type === "run_end") {{
      const fs = String(ev.final_status || "PASS").trim();
      const isOk = fs.toUpperCase().indexOf("PASS") === 0;
      for (const id of order) {{
        const ag = state.agents[id];
        if (ag.convoId) cancelConvo(ag.convoId, id);
        ag.busy = true;
        ag.afterReturn = null;
        moveToSeat(ag, AGENTS[id].loungeSeat, isOk ? "done" : "error", isOk ? "Hoàn tất!" : (fs || "Dừng vì lỗi!"), isOk ? null : "error");
      }}
      return {{ kind: "run_end", isOk, fs, ev, phase: "walk", minSec: 2.5, elapsed: 0 }};
    }}
    return {{ kind: "instant", ev, phase: "done", minSec: 0.1, elapsed: 0 }};
  }}

  function stepPresentation(dt, mult) {{
    if (!state.activeCue && state.presQueue.length > 0) {{
      state.activeCue = _startCue(state.presQueue.shift());
    }}
    const cue = state.activeCue;
    if (!cue) return;
    const minTarget = mult > 1.2 ? Math.max(0.6, cue.minSec * 0.5) : cue.minSec;
    const isArrived = (ag) => !ag || (ag.path.length === 0 && (ag.seatPhase === "none" || ag.seatPhase === "seated"));

    if (cue.kind === "instant") {{
      state.activeCue = null;
      return;
    }}
    if (cue.kind === "stage_work") {{
      const ag = state.agents[cue.agentId];
      if (cue.phase === "go_desk") {{
        if (ag && ag.seatPhase === "seated") cue.phase = "working";
      }} else {{
        cue.elapsed += dt * mult;
        if (cue.elapsed >= minTarget) state.activeCue = null;
      }}
      return;
    }}
    if (cue.kind === "pm_send" || cue.kind === "brief") {{
      cue.elapsed += dt * mult;
      if (cue.elapsed >= minTarget) state.activeCue = null;
      return;
    }}
    if (cue.kind === "handoff") {{
      const fromAg = state.agents[cue.fromId];
      const toAg = state.agents[cue.toId];
      if (cue.phase === "walk") {{
        cue.walkElapsed = (cue.walkElapsed || 0) + dt * mult;
        if ((isArrived(fromAg) && isArrived(toAg)) || cue.walkElapsed > 8.0) cue.phase = "hold";
      }} else {{
        cue.elapsed += dt * mult;
        if (cue.elapsed >= minTarget) {{
          if (fromAg) {{
            fromAg.busy = false;
            moveToSeat(fromAg, cue.afterSeat, "done", "Xong!", null);
          }}
          state.activeCue = null;
        }}
      }}
      return;
    }}
    if (cue.kind === "tester_fail") {{
      const tester = state.agents.tester;
      const dev = state.agents.dev;
      if (cue.phase === "walk") {{
        cue.walkElapsed = (cue.walkElapsed || 0) + dt * mult;
        if ((isArrived(tester) && dev && dev.seatPhase === "seated") || cue.walkElapsed > 8.0) cue.phase = "hold";
      }} else {{
        cue.elapsed += dt * mult;
        if (cue.elapsed >= minTarget) {{
          if (tester) moveToSeat(tester, AGENTS.tester.deskSeat, "waiting", "Chờ Dev sửa...", null);
          state.activeCue = null;
        }}
      }}
      return;
    }}
    if (cue.kind === "group_seat" || cue.kind === "run_end") {{
      const allSeated = Object.values(state.agents).every(a => a.seatPhase === "seated");
      if (cue.phase === "walk") {{
        cue.walkElapsed = (cue.walkElapsed || 0) + dt * mult;
        if (allSeated || cue.walkElapsed > 9.0) cue.phase = "hold";
      }} else {{
        cue.elapsed += dt * mult;
        if (cue.elapsed >= minTarget) {{
          if (cue.kind === "run_end") {{
            state.runActive = false;
            state.lastFixRound = Number(cue.ev.fix_round || 0);
            state.lastRequests = Number(cue.ev.requests || state.latestRequests || 0);
            if (cue.isOk) {{
              state.lastContext = state.lastFixRound > 0 ? "after_fix_pass" : "after_pass_r1";
            }} else if (cue.fs.indexOf("giới hạn") !== -1) {{
              state.lastContext = "after_request_limit";
            }} else {{
              state.lastContext = "after_quota_error";
            }}
            state.lastSummary = `Lượt gần nhất: ${{cue.fs}} · ${{state.lastRequests}} request · ${{state.simTime.toFixed(1)}}s`;
            statusLine.textContent = state.lastSummary;
            hudStage.textContent = "STAGE: RẢNH";
            state.celebrateUntil = state.ambientTime + 1.0 * ambientScale;
          }}
          state.activeCue = null;
        }}
      }}
    }}
  }}

  btnPlay.addEventListener("click", () => {{
    playing = !playing;
    btnPlay.textContent = playing ? "Dừng" : "Phát";
  }});
  btnReplay.addEventListener("click", () => {{
    resetSim();
    playing = true;
    btnPlay.textContent = "Dừng";
  }});
  selSpeed.addEventListener("change", () => {{
    speed = parseFloat(selSpeed.value) || 1.0;
  }});
  if (btnToggleChatter) {{
    btnToggleChatter.addEventListener("click", () => {{
      chatterEnabled = !chatterEnabled;
      btnToggleChatter.textContent = chatterEnabled ? "Hội thoại: Bật" : "Hội thoại: Tắt";
      btnToggleChatter.setAttribute("aria-pressed", chatterEnabled ? "true" : "false");
      if (!chatterEnabled) {{
        for (const cv of [...state.activeConvos]) cancelConvo(cv.id, "");
      }}
    }});
  }}
  if (btnToggleRoam) {{
    btnToggleRoam.addEventListener("click", () => {{
      roamEnabled = !roamEnabled;
      btnToggleRoam.textContent = roamEnabled ? "Đi lại tự nhiên: Bật" : "Đi lại tự nhiên: Tắt";
      btnToggleRoam.setAttribute("aria-pressed", roamEnabled ? "true" : "false");
    }});
  }}

  function update(dt) {{
    if (!playing) return;
    state.ambientTime += dt * speed;
    if (state.runActive || (currentMode === "demo" || currentMode === "replay")) {{
      state.simTime += dt * speed;
    }}
    const lagSec = DATA.liveMode ? Math.round(estQueueSeconds()) : 0;
    const presMult = lagSec > 25 ? 1.8 : 1.0;
    if (hudLag) {{
      if (DATA.liveMode && (state.presQueue.length > 0 || (state.activeCue && state.realRunEnded)) && lagSec > 1) {{
        hudLag.textContent = `đang chiếu lại sự kiện (trễ ~${{lagSec}}s)`;
        hudLag.style.display = "inline-flex";
      }} else {{
        hudLag.style.display = "none";
      }}
    }}
    if (DATA.liveMode) {{
      stepPresentation(dt * speed, presMult);
    }} else if ((currentMode === "demo" || currentMode === "replay") && DATA.events.length > 0) {{
      while (state.evIndex < DATA.events.length && state.simTime >= DATA.events[state.evIndex].t) {{
        applyEvent(DATA.events[state.evIndex]);
        state.evIndex++;
      }}
    }}

    if (!state.runActive && state.celebrateUntil > 0 && state.ambientTime >= state.celebrateUntil) {{
      state.celebrateUntil = 0;
      for (const ag of Object.values(state.agents)) {{
        ag.busy = false;
        ag.status = "idle";
        ag.bubble = "";
        ag.carry = null;
        ag.nextIdleAt = state.ambientTime + randRange(1.0, 4.0) * ambientScale;
      }}
      if (state.lastSummary) statusLine.textContent = state.lastSummary;
    }}

    if (DATA.liveMode) {{
      hudTime.textContent = state.runActive ? `${{state.simTime.toFixed(1)}}s (LIVE)` : "RẢNH";
    }} else if (currentMode === "ambient") {{
      hudTime.textContent = "TỰ NHIÊN";
    }} else {{
      const totalDisp = Math.max(maxTime, 0.1);
      hudTime.textContent = `${{Math.min(state.simTime, totalDisp).toFixed(1)}}s / ${{totalDisp.toFixed(1)}}s`;
    }}

    if (!state.runActive && state.celebrateUntil === 0 && chatterEnabled && roamEnabled && state.ambientTime >= state.nextConvoAt) {{
      state.nextConvoAt = state.ambientTime + randRange(4.0, 9.0) * ambientScale;
      startRandomConversation();
    }}
    for (const cv of [...state.activeConvos]) {{
      const agA = state.agents[cv.a], agB = state.agents[cv.b];
      if (!agA || !agB || agA.busy || agB.busy) {{
        cancelConvo(cv.id, "");
        continue;
      }}
      if (cv.phase === "walking") {{
        if (agA.path.length === 0 && agB.path.length === 0) {{
          agA.dir = cv.dirA; agB.dir = cv.dirB;
          cv.phase = "talking";
          cv.nextLineAt = state.ambientTime;
        }}
      }} else if (cv.phase === "talking" && state.ambientTime >= cv.nextLineAt) {{
        if (cv.stepIdx >= cv.lines.length) {{
          agA.lastTalkAt = state.ambientTime;
          agB.lastTalkAt = state.ambientTime;
          cancelConvo(cv.id, "");
        }} else {{
          const line = cv.lines[cv.stepIdx++];
          agA.bubble = line.speaker === agA.id ? line.text : "";
          agB.bubble = line.speaker === agB.id ? line.text : "";
          cv.nextLineAt = state.ambientTime + randRange(2.0, 3.0) * ambientScale;
        }}
      }}
    }}

    const movePx = 56 * dt * speed * (DATA.liveMode && estQueueSeconds() > 25 ? 1.8 : 1.0);
    for (const ag of Object.values(state.agents)) {{
      if (ag.seatPhase === "unseating" && ag.slideFrom && ag.slideTo) {{
        ag.slideT += dt * speed / 0.22;
        if (ag.slideT >= 1.0) {{
          ag.px = ag.slideTo[0];
          ag.py = ag.slideTo[1];
          ag.gx = Math.round(ag.px / TILE);
          ag.gy = Math.round(ag.py / TILE);
          const nextAct = ag.afterUnseat;
          ag.afterUnseat = null;
          ag.seatPhase = "none";
          ag.seatId = null;
          if (nextAct && nextAct.kind === "seat") {{
            const s = SEATS[nextAct.seatId];
            ag.seatId = nextAct.seatId;
            ag.seatPhase = "approaching";
            _beginWalkTo(ag, s.approach, "walking", s.dir, nextAct.bubble, nextAct.carry);
            ag.pendingStatus = nextAct.nextStatus;
          }} else if (nextAct && nextAct.kind === "walk") {{
            _beginWalkTo(ag, nextAct.target, nextAct.nextStatus, nextAct.endDir, nextAct.bubble, nextAct.carry);
          }}
        }} else {{
          const t = ag.slideT;
          ag.px = ag.slideFrom[0] + (ag.slideTo[0] - ag.slideFrom[0]) * t;
          ag.py = ag.slideFrom[1] + (ag.slideTo[1] - ag.slideFrom[1]) * t;
        }}
        continue;
      }}
      if (ag.seatPhase === "sliding" && ag.slideFrom && ag.slideTo) {{
        ag.slideT += dt * speed / 0.25;
        if (ag.slideT >= 1.0) {{
          const s = SEATS[ag.seatId];
          ag.px = ag.slideTo[0];
          ag.py = ag.slideTo[1];
          ag.gx = s.chairTile[0];
          ag.gy = s.chairTile[1];
          ag.seatPhase = "seated";
          ag.status = ag.pendingStatus;
          ag.dir = s.dir;
        }} else {{
          const t = ag.slideT;
          ag.px = ag.slideFrom[0] + (ag.slideTo[0] - ag.slideFrom[0]) * t;
          ag.py = ag.slideFrom[1] + (ag.slideTo[1] - ag.slideFrom[1]) * t;
        }}
        continue;
      }}
      if (ag.path.length > 0) {{
        const [nx, ny] = ag.path[0];
        const tx = nx * TILE, ty = ny * TILE;
        const dx = tx - ag.px, dy = ty - ag.py;
        const dist = Math.hypot(dx, dy);
        if (dist > 1.5) {{
          if (Math.abs(dx) >= Math.abs(dy)) ag.dir = dx > 0 ? "right" : "left";
          else ag.dir = dy > 0 ? "down" : "up";
        }}
        if (Math.hypot(ag.px - ag.lastPx, ag.py - ag.lastPy) < 0.25) {{
          ag.stuckTime += dt;
          if (ag.stuckTime > 5.0 && !ag.busy) {{
            ag.path = [];
            ag.status = "idle";
            ag.stuckTime = 0;
            ag.nextIdleAt = state.ambientTime + 0.5;
            continue;
          }}
        }} else {{
          ag.stuckTime = 0;
          ag.lastPx = ag.px;
          ag.lastPy = ag.py;
        }}
        if (dist <= movePx) {{
          ag.px = tx; ag.py = ty;
          ag.gx = nx; ag.gy = ny;
          ag.path.shift();
          if (ag.path.length === 0) {{
            if (ag.seatPhase === "approaching" && ag.seatId && SEATS[ag.seatId]) {{
              const s = SEATS[ag.seatId];
              ag.seatPhase = "sliding";
              ag.slideFrom = [ag.px, ag.py];
              ag.slideTo = [s.seatPx[0], s.seatPx[1]];
              ag.slideT = 0;
              ag.dir = s.dir;
            }} else {{
              ag.status = ag.pendingStatus;
              ag.dir = ag.endDir;
            }}
            if (ag.afterReturn) {{
              const ret = ag.afterReturn;
              ag.afterReturn = null;
              ag.returnTimer = setTimeout(() => {{
                ag.returnTimer = null;
                if (state.agents[ag.id]) {{
                  ag.busy = !!ret.doneBusy;
                  ag.nextIdleAt = state.ambientTime + randRange(3.0, 6.0) * ambientScale;
                  if (ret.seatId) moveToSeat(ag, ret.seatId, ret.status, ret.bubble, null);
                  else moveTo(ag, ret.target, ret.status, ret.dir, ret.bubble, null);
                }}
              }}, Math.round(700 / speed));
            }}
          }}
        }} else {{
          const candX = ag.px + (dx / dist) * movePx;
          const candY = ag.py + (dy / dist) * movePx;
          const hitOther = collidesOtherAgent(ag, candX, candY);
          const allowPass = !hitOther || (ag.busy && ag.stuckTime > 1.8);
          if (!collidesFurniture(candX, candY) && allowPass) {{
            ag.px = candX;
            ag.py = candY;
          }} else if (hitOther) {{
            ag.stuckTime += dt;
            if (ag.stuckTime > 0.35) {{
              if (!ag.busy && ag.stuckTime > 1.2) {{
                ag.path = [];
                ag.status = "idle";
                ag.stuckTime = 0;
                ag.nextIdleAt = state.ambientTime + 0.5;
              }} else {{
                const dest = ag.path[ag.path.length - 1];
                if (dest) {{
                  const newP = bfsPath(ag.gx, ag.gy, dest[0], dest[1], ag.id, true);
                  if (newP.length > 0) ag.path = newP;
                }}
              }}
            }}
          }} else {{
            // Nudge nhẹ về tâm ô hiện tại nếu sát mép vật cản
            ag.px += (ag.gx * TILE - ag.px) * 0.4;
            ag.py += (ag.gy * TILE - ag.py) * 0.4;
          }}
        }}
      }} else if (!ag.busy && !ag.convoId && !state.runActive && state.celebrateUntil === 0 && roamEnabled && state.ambientTime >= (ag.nextIdleAt || 0)) {{
        const pick = pickWeightedActivity(ag);
        ag.nextIdleAt = state.ambientTime + randRange(4.0, 15.0) * ambientScale;
        if (pick.seatId) {{
          moveToSeat(ag, pick.seatId, pick.status, pick.bubble, null);
        }} else if (pick.target[0] !== ag.gx || pick.target[1] !== ag.gy) {{
          moveTo(ag, pick.target, pick.status, pick.dir, pick.bubble, null);
        }} else {{
          ag.status = pick.status;
          ag.dir = pick.dir;
          ag.bubble = pick.bubble || "";
        }}
      }}
    }}
  }}

  function drawImg(key, dx, dy, dw, dh) {{
    const im = imgs[key];
    if (im && im.complete && im.naturalWidth > 0) {{
      ctx.drawImage(im, dx, dy, dw || im.naturalWidth, dh || im.naturalHeight);
      return true;
    }}
    const w = dw || 16, h = dh || 16;
    // Chế độ không tài sản: tự vẽ bằng fillRect gọn đẹp, không phụ thuộc file PNG
    if (key === "floor_wood") {{
      ctx.fillStyle = "#7c4722"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#6a3b1a"; ctx.fillRect(dx, dy + 15, w, 1); ctx.fillRect(dx + 15, dy, 1, h);
      return true;
    }}
    if (key === "mo_bookshelf") {{
      ctx.fillStyle = "#451a03"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#92400e"; ctx.fillRect(dx + 1, dy + 1, w - 2, h - 2);
      ctx.fillStyle = "#1e293b"; ctx.fillRect(dx + 2, dy + 4, w - 4, 8); ctx.fillRect(dx + 2, dy + 16, w - 4, 8);
      const cols = ["#ef4444", "#3b82f6", "#22c55e", "#eab308"];
      for (let i = 0; i < w - 6; i += 4) {{
        ctx.fillStyle = cols[(i / 4) % 4];
        ctx.fillRect(dx + 3 + i, dy + 5, 3, 7);
        ctx.fillRect(dx + 3 + i, dy + 17, 3, 7);
      }}
      return true;
    }}
    if (key === "mo_clock") {{
      ctx.fillStyle = "#1e293b"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#f8fafc"; ctx.fillRect(dx + 1, dy + 1, w - 2, h - 2);
      ctx.fillStyle = "#0f172a"; ctx.fillRect(dx + 5, dy + 3, 1, 4); ctx.fillRect(dx + 5, dy + 6, 4, 1);
      return true;
    }}
    if (key === "pl_door") {{
      ctx.fillStyle = "#29180c"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#854d0e"; ctx.fillRect(dx + 2, dy + 2, w - 4, h - 2);
      ctx.fillStyle = "#eab308"; ctx.fillRect(dx + w - 7, dy + Math.floor(h / 2), 3, 3);
      return true;
    }}
    if (key === "pl_note" || key === "pl_chart" || key === "mo_whiteboard" || key === "pi_painting_mountain") {{
      ctx.fillStyle = "#334155"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = key === "pi_painting_mountain" ? "#38bdf8" : "#f8fafc";
      ctx.fillRect(dx + 2, dy + 2, w - 4, h - 4);
      if (key === "pi_painting_mountain") {{
        ctx.fillStyle = "#16a34a"; ctx.fillRect(dx + 2, dy + Math.floor(h * 0.55), w - 4, Math.floor(h * 0.35));
      }} else if (key === "pl_chart" || key === "mo_whiteboard") {{
        ctx.fillStyle = "#22c55e"; ctx.fillRect(dx + 4, dy + 6, 4, h - 10);
        ctx.fillStyle = "#3b82f6"; ctx.fillRect(dx + 10, dy + 8, 4, h - 12);
        ctx.fillStyle = "#ef4444"; ctx.fillRect(dx + 16, dy + 5, 4, h - 9);
      }}
      return true;
    }}
    if (key === "pl_extinguisher") {{
      ctx.fillStyle = "#dc2626"; ctx.fillRect(dx + 2, dy + 3, w - 4, h - 4);
      ctx.fillStyle = "#1e293b"; ctx.fillRect(dx + 3, dy, w - 6, 3);
      return true;
    }}
    if (key === "mo_plant_big" || key === "mo_plant_small") {{
      ctx.fillStyle = "#15803d"; ctx.fillRect(dx + 2, dy + 1, w - 4, Math.floor(h * 0.6));
      ctx.fillStyle = "#22c55e"; ctx.fillRect(dx + 4, dy + 3, w - 8, Math.floor(h * 0.4));
      ctx.fillStyle = "#92400e"; ctx.fillRect(dx + 4, dy + Math.floor(h * 0.6), w - 8, Math.floor(h * 0.35));
      return true;
    }}
    if (key === "mo_sofa") {{
      ctx.fillStyle = "#0f766e"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#14b8a6"; ctx.fillRect(dx + 3, dy + 5, w - 6, h - 8);
      return true;
    }}
    if (key === "mo_coffee_table" || key === "pi_round_table" || key === "pl_desk") {{
      ctx.fillStyle = "#451a03"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = key === "pl_desk" ? "#e5c89b" : "#b45309";
      ctx.fillRect(dx + 1, dy + 1, w - 2, h - 6);
      ctx.fillStyle = "#78350f"; ctx.fillRect(dx + 2, dy + h - 5, 4, 4); ctx.fillRect(dx + w - 6, dy + h - 5, 4, 4);
      return true;
    }}
    if (key === "pl_monitor" || key === "mo_laptop_open") {{
      ctx.fillStyle = "#0f172a"; ctx.fillRect(dx, dy, w, h - 3);
      ctx.fillStyle = "#3b82f6"; ctx.fillRect(dx + 2, dy + 2, w - 4, h - 7);
      ctx.fillStyle = "#64748b"; ctx.fillRect(dx + Math.floor(w / 2) - 3, dy + h - 3, 6, 3);
      return true;
    }}
    if (key === "pl_keyboard" || key === "pl_mouse" || key === "pl_mug" || key === "mo_mug" || key === "pl_papers" || key === "pl_pen_holder") {{
      ctx.fillStyle = key.includes("mug") ? "#f8fafc" : (key === "pl_pen_holder" ? "#2563eb" : "#cbd5e1");
      ctx.fillRect(dx, dy, w, h);
      return true;
    }}
    if (key.startsWith("mo_chair_office")) {{
      ctx.fillStyle = "#1e293b"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#475569"; ctx.fillRect(dx + 2, dy + 2, w - 4, h - 5);
      return true;
    }}
    if (key === "pi_rug_beige") {{
      ctx.fillStyle = "#ca8a04"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = "#fef3c7"; ctx.fillRect(dx + 4, dy + 4, w - 8, h - 8);
      return true;
    }}
    if (key === "mo_filing_cabinet" || key === "mo_printer" || key === "mo_trash_bin" || key === "mo_water_dispenser") {{
      ctx.fillStyle = "#475569"; ctx.fillRect(dx, dy, w, h);
      ctx.fillStyle = key === "mo_water_dispenser" ? "#38bdf8" : "#cbd5e1";
      ctx.fillRect(dx + 2, dy + 2, w - 4, key === "mo_water_dispenser" ? Math.floor(h * 0.4) : h - 4);
      return true;
    }}
    return false;
  }}

  function drawMug(x, y) {{
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(x, y + 1, 6, 6);
    ctx.fillRect(x + 6, y + 2, 2, 4);
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(x + 1, y + 2, 4, 4);
    ctx.fillRect(x + 6, y + 3, 1, 2);
    ctx.fillStyle = "#78350f";
    ctx.fillRect(x + 2, y + 2, 2, 1);
  }}

  function drawStool(x, y) {{
    // Ghế đẩu tròn xanh có viền tối và chân ghế
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(x + 2, y + 7, 2, 3);
    ctx.fillRect(x + 8, y + 7, 2, 3);
    ctx.fillRect(x, y + 1, 12, 7);
    ctx.fillStyle = "#15803d";
    ctx.fillRect(x + 1, y + 2, 10, 5);
    ctx.fillStyle = "#22c55e";
    ctx.fillRect(x + 2, y + 2, 8, 3);
    ctx.fillStyle = "#86efac";
    ctx.fillRect(x + 3, y + 2, 4, 1);
  }}

  function drawWoodTable(x, y, w, h, hasLegs) {{
    // Mặt bàn gỗ sáng có viền tối và chân bàn (không dùng sprite tủ ngăn kéo)
    ctx.fillStyle = "#2a1810";
    ctx.fillRect(x, y, w, h);
    if (hasLegs) {{
      ctx.fillRect(x + 2, y + h, 5, 4);
      ctx.fillRect(x + w - 7, y + h, 5, 4);
      ctx.fillStyle = "#7c4722";
      ctx.fillRect(x + 3, y + h, 3, 3);
      ctx.fillRect(x + w - 6, y + h, 3, 3);
    }}
    ctx.fillStyle = "#8a5a36";
    ctx.fillRect(x + 1, y + h - 4, w - 2, 3);
    ctx.fillStyle = "#c48a4f";
    ctx.fillRect(x + 1, y + 1, w - 2, h - 5);
    ctx.fillStyle = "#dfb07a";
    ctx.fillRect(x + 2, y + 2, w - 4, 2);
  }}

  function drawMonitor(x, y, active, dir) {{
    if (dir === "up") {{
      // Màn hình CRT nhìn thẳng (phong cách MetroCity/retro) + bàn phím + chuột
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(x + 1, y, 14, 1);
      ctx.fillRect(x, y + 1, 16, 11);
      ctx.fillRect(x + 4, y + 12, 8, 2);
      // Vỏ CRT xám sáng có khối nổi
      ctx.fillStyle = "#e2e8f0";
      ctx.fillRect(x + 1, y + 1, 14, 2);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillRect(x + 1, y + 3, 14, 8);
      ctx.fillStyle = "#94a3b8";
      ctx.fillRect(x + 2, y + 10, 12, 1);
      ctx.fillRect(x + 5, y + 12, 6, 1);
      // Viền màn hình & mặt kính CRT
      ctx.fillStyle = "#475569";
      ctx.fillRect(x + 2, y + 2, 12, 8);
      ctx.fillStyle = active ? "#1e3a2f" : "#2d1e2b";
      ctx.fillRect(x + 3, y + 3, 10, 6);
      if (active) {{
        ctx.fillStyle = "#4ade80";
        ctx.fillRect(x + 4, y + 4, 6, 1);
        ctx.fillRect(x + 4, y + 6, 8, 1);
        ctx.fillStyle = "#bbf7d0";
        ctx.fillRect(x + 4, y + 7, 4, 1);
      }} else {{
        ctx.fillStyle = "#f1f5f9";
        ctx.fillRect(x + 11, y + 4, 1, 1);
      }}
      // Bàn phím & chuột ngay phía trước trên mặt bàn
      ctx.fillStyle = "#334155";
      ctx.fillRect(x + 1, y + 15, 10, 4);
      ctx.fillRect(x + 13, y + 15, 3, 4);
      ctx.fillStyle = "#e2e8f0";
      ctx.fillRect(x + 2, y + 16, 8, 2);
      ctx.fillRect(x + 14, y + 16, 1, 2);
      return;
    }}

    // Màn hình LCD mỏng 3/4 nhìn nghiêng (đồng bộ tông Modern Office với bàn PM/Designer)
    const faceLeft = dir === "right";
    const scrMain = active ? "#2563eb" : "#1e293b";
    const scrGlow = active ? "#60a5fa" : "#334155";
    const scrCode = active ? "#e0f2fe" : "#475569";
    if (faceLeft) {{
      // Màn hình quay sang trái (về phía Dev), mặt nghiêng thấy rõ viền & màn xanh
      // Đế màn hình
      ctx.fillStyle = "#191820";
      ctx.fillRect(x + 4, y + 12, 6, 3);
      ctx.fillStyle = "#5a5d72";
      ctx.fillRect(x + 5, y + 13, 4, 1);
      // Thân màn hình mỏng (nghiêng 3/4)
      ctx.fillStyle = "#191820";
      ctx.fillRect(x + 3, y, 7, 13);
      ctx.fillStyle = "#3f4152";
      ctx.fillRect(x + 4, y + 1, 5, 11);
      ctx.fillStyle = "#5a5d72";
      ctx.fillRect(x + 7, y + 1, 2, 11);
      // Mặt màn hình LCD hướng trái
      ctx.fillStyle = scrMain;
      ctx.fillRect(x + 4, y + 2, 3, 9);
      ctx.fillStyle = scrGlow;
      ctx.fillRect(x + 4, y + 3, 2, 5);
      ctx.fillStyle = scrCode;
      ctx.fillRect(x + 4, y + 4, 2, 1);
      ctx.fillRect(x + 4, y + 6, 1, 1);
      // Bàn phím & chuột bên trái màn hình
      ctx.fillStyle = "#191820";
      ctx.fillRect(x - 3, y + 3, 4, 8);
      ctx.fillRect(x - 3, y + 12, 3, 3);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillRect(x - 2, y + 4, 2, 6);
      ctx.fillRect(x - 2, y + 13, 1, 1);
    }} else {{
      // Màn hình quay sang phải (về phía Tester)
      ctx.fillStyle = "#191820";
      ctx.fillRect(x + 2, y + 12, 6, 3);
      ctx.fillStyle = "#5a5d72";
      ctx.fillRect(x + 3, y + 13, 4, 1);
      // Thân màn hình mỏng (nghiêng 3/4)
      ctx.fillStyle = "#191820";
      ctx.fillRect(x + 2, y, 7, 13);
      ctx.fillStyle = "#3f4152";
      ctx.fillRect(x + 3, y + 1, 5, 11);
      ctx.fillStyle = "#5a5d72";
      ctx.fillRect(x + 3, y + 1, 2, 11);
      // Mặt màn hình LCD hướng phải
      ctx.fillStyle = scrMain;
      ctx.fillRect(x + 5, y + 2, 3, 9);
      ctx.fillStyle = scrGlow;
      ctx.fillRect(x + 6, y + 3, 2, 5);
      ctx.fillStyle = scrCode;
      ctx.fillRect(x + 6, y + 4, 2, 1);
      ctx.fillRect(x + 7, y + 6, 1, 1);
      // Bàn phím & chuột bên phải màn hình
      ctx.fillStyle = "#191820";
      ctx.fillRect(x + 11, y + 3, 4, 8);
      ctx.fillRect(x + 12, y + 12, 3, 3);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillRect(x + 12, y + 4, 2, 6);
      ctx.fillRect(x + 13, y + 13, 1, 1);
    }}
  }}

  function drawScene(nowMs) {{
    ctx.imageSmoothingEnabled = false;
    // Khung viền tối ngoài cùng
    ctx.fillStyle = "#0b0f17";
    ctx.fillRect(0, 0, W, H);

    // === 1. SÀN PHÒNG TRÁI (x=1..15, y=3..13) & PHÒNG PHẢI (x=17..26, y=3..13) ===
    ctx.save();
    ctx.beginPath();
    ctx.rect(TILE, 3 * TILE, 15 * TILE, 11 * TILE);
    ctx.clip();
    for (let y = 3 * TILE; y < (ROWS - 1) * TILE; y += 32) {{
      for (let x = TILE; x < 16 * TILE; x += 32) {{
        if (!drawImg("floor_wood", x, y, 32, 32)) {{
          ctx.fillStyle = "#7c4722";
          ctx.fillRect(x, y, 32, 32);
        }}
      }}
    }}
    ctx.restore();

    // Phòng phải: nền xanh xám đồng nhất cho phòng họp
    ctx.fillStyle = "#3f6587";
    ctx.fillRect(16 * TILE, 3 * TILE, 11 * TILE, 11 * TILE);

    // === 2. TƯỜNG TRÊN & TƯỜNG NGĂN GIỮA 2 PHÒNG (x=16) ===
    ctx.fillStyle = "#cbd5e1";
    ctx.fillRect(TILE, 12, 15 * TILE, 18);
    ctx.fillStyle = "#7c8ea6";
    ctx.fillRect(TILE, 30, 15 * TILE, 16);
    ctx.fillStyle = "#475569";
    ctx.fillRect(TILE, 46, 15 * TILE, 2);
    // Phòng phải
    ctx.fillStyle = "#2b3952";
    ctx.fillRect(17 * TILE, 12, 10 * TILE, 34);
    ctx.fillStyle = "#182030";
    ctx.fillRect(17 * TILE, 46, 10 * TILE, 2);

    // Tường ngăn giữa 2 phòng (x=16, chừa cửa thông rộng y=6..9 để đi thẳng không phải vòng lên)
    ctx.fillStyle = "#111827";
    ctx.fillRect(16 * TILE, 12, TILE, 5 * TILE + 4);
    ctx.fillRect(16 * TILE, 10 * TILE, TILE, 4 * TILE);
    ctx.fillStyle = "#2b3952";
    ctx.fillRect(16 * TILE + 2, 5 * TILE, TILE - 4, 16);
    ctx.fillRect(16 * TILE + 2, 10 * TILE, TILE - 4, 16);

    // === 3. TRANG TRÍ TƯỜNG ===
    // Phòng trái: kệ sách trái -> đồng hồ -> cửa giữa -> giấy ghi chú -> kệ sách phải -> tranh -> bình chữa cháy
    drawImg("mo_bookshelf", 2 * TILE, 6, 28, 42);
    drawImg("mo_clock", 4 * TILE + 6, 18, 12, 13);
    drawImg("pl_door", 6 * TILE + 4, 5, 28, 43);
    drawImg("pl_note", 8 * TILE + 8, 18, 11, 14);
    drawImg("mo_bookshelf", 10 * TILE, 6, 28, 42);
    drawImg("pi_painting_mountain", 13 * TILE, 15, 26, 19);
    drawImg("pl_extinguisher", 16 * TILE + 2, 3 * TILE + 4, 11, 17);

    // Phòng phải: tranh núi + bảng trắng họp + biểu đồ + cây góc trên trái
    drawImg("mo_plant_big", 17 * TILE, 28, 22, 22);
    drawImg("pi_painting_mountain", 18 * TILE + 8, 16, 22, 17);
    drawImg("mo_whiteboard", 20 * TILE + 6, 13, 34, 28);
    drawImg("pl_chart", 23 * TILE, 17, 22, 16);

    // === 4. NỘI THẤT + GHẾ + NHÂN VẬT SẮP XẾP THEO ĐỘ SÂU (Y-SORT) ===
    const pmWork = state.agents.pm.status === "working";
    const desWork = state.agents.designer.status === "working";
    const devWork = state.agents.dev.status === "working";
    const tstWork = state.agents.tester.status === "working";
    const staffDesks = [
      {{ id: "designer", dx: 2 * TILE,  dy: 8 * TILE + 10, work: desWork, c1: "#f472b6", c2: "#fde047", prop: "pl_pen_holder" }},
      {{ id: "dev",      dx: 6 * TILE,  dy: 8 * TILE + 10, work: devWork, c1: "#38bdf8", c2: "#4ade80", prop: "pl_mug" }},
      {{ id: "tester",   dx: 10 * TILE, dy: 8 * TILE + 10, work: tstWork, c1: "#a78bfa", c2: "#fde047", prop: "pl_papers" }},
    ];

    // Thảm phòng họp luôn nằm dưới cùng
    drawImg("pi_rug_beige", 18 * TILE + 6, 4 * TILE + 12, 102, 76);

    const drawList = [];
    for (const f of FURNITURE) {{
      if (f.kind === "sofa") {{
        drawList.push({{ zY: f.zBaseY, draw: () => {{
          drawImg("mo_sofa", TILE + 2, 3 * TILE + 8, 44, 23);
          drawImg("mo_coffee_table", TILE + 8, 5 * TILE + 2, 30, 13);
          drawImg("mo_mug", TILE + 18, 5 * TILE + 2, 9, 8);
          drawImg("mo_plant_small", 4 * TILE + 2, 3 * TILE + 12, 14, 14);
        }} }});
      }} else if (f.kind === "pm_desk") {{
        drawList.push({{ zY: f.zBaseY, draw: () => {{
          ctx.fillStyle = "#2a1810"; ctx.fillRect(11 * TILE - 2, 4 * TILE + 12, 52, 24);
          ctx.fillStyle = "#7c3f1d"; ctx.fillRect(11 * TILE - 1, 5 * TILE + 7, 50, 4);
          ctx.fillStyle = "#9a5328"; ctx.fillRect(11 * TILE - 1, 4 * TILE + 13, 50, 18);
          ctx.fillStyle = "#b86b3a"; ctx.fillRect(11 * TILE,     4 * TILE + 14, 48, 2);
          ctx.fillStyle = "#2a1810";
          ctx.fillRect(11 * TILE,      5 * TILE + 12, 5, 5);
          ctx.fillRect(11 * TILE + 36, 5 * TILE + 11, 13, 6);
          ctx.fillStyle = "#7c3f1d";
          ctx.fillRect(11 * TILE + 1,  5 * TILE + 12, 3, 4);
          ctx.fillRect(11 * TILE + 37, 5 * TILE + 12, 11, 4);
          ctx.fillStyle = "#191820"; ctx.fillRect(12 * TILE + 10, 4 * TILE + 4, 20, 15);
          ctx.fillRect(12 * TILE + 16, 4 * TILE + 19, 8, 3);
          ctx.fillStyle = pmWork ? "#334155" : "#27273a"; ctx.fillRect(12 * TILE + 11, 4 * TILE + 5, 18, 12);
          ctx.fillStyle = pmWork ? "#4ade80" : "#475569"; ctx.fillRect(12 * TILE + 19, 4 * TILE + 15, 2, 1);
          ctx.fillStyle = "#191820"; ctx.fillRect(11 * TILE + 3, 4 * TILE + 12, 6, 8);
          ctx.fillStyle = "#dc2626"; ctx.fillRect(11 * TILE + 3, 4 * TILE + 12, 5, 4);
          drawImg("pl_mug", 11 * TILE + 12, 4 * TILE + 14, 8, 9);
          drawImg("pl_papers", 11 * TILE + 2, 4 * TILE + 22, 11, 9);
        }} }});
      }} else if (f.kind === "staff_desk") {{
        const d = staffDesks[f.idx];
        drawList.push({{ zY: f.zBaseY, draw: () => {{
          drawImg("pl_desk", d.dx, d.dy + 4, 34, 28);
          drawImg("pl_monitor", d.dx + 7, d.dy - 5, 19, 21);
          if (d.work) {{
            const pulse = reduceMotion ? 0 : Math.floor(nowMs / 250) % 2;
            ctx.fillStyle = "#0f172a"; ctx.fillRect(d.dx + 9, d.dy - 2, 15, 9);
            ctx.fillStyle = d.c1; ctx.fillRect(d.dx + 10, d.dy, 7 + pulse * 3, 1);
            ctx.fillStyle = d.c2; ctx.fillRect(d.dx + 10, d.dy + 3, 10 - pulse * 2, 1);
          }}
          drawImg("pl_keyboard", d.dx + 8, d.dy + 13, 14, 7);
          drawImg("pl_mouse", d.dx + 24, d.dy + 15, 5, 5);
          drawImg(d.prop, d.dx + 2, d.dy + 6, 8, 9);
          ctx.fillStyle = "#1e293b"; ctx.fillRect(d.dx + 34, d.dy + 14, 7, 15);
          ctx.fillStyle = "#94a3b8"; ctx.fillRect(d.dx + 35, d.dy + 15, 5, 13);
          ctx.fillStyle = "#334155"; ctx.fillRect(d.dx + 36, d.dy + 17, 3, 2);
          ctx.fillStyle = d.work ? "#4ade80" : "#64748b"; ctx.fillRect(d.dx + 36, d.dy + 22, 2, 2);
        }} }});
      }} else if (f.kind === "cabinet") {{
        drawList.push({{ zY: f.zBaseY, draw: () => {{
          drawImg("mo_filing_cabinet", TILE + 2, 11 * TILE + 12, 16, 28);
          drawImg("mo_printer", TILE + 2, 11 * TILE + 2, 16, 15);
        }} }});
      }} else if (f.kind === "meet_table") {{
        drawList.push({{ zY: f.zBaseY, draw: () => {{
          drawImg("pi_round_table", 20 * TILE + 6, 5 * TILE + 14, 46, 40);
          drawImg("mo_laptop_open", 20 * TILE + 12, 6 * TILE + 3, 16, 14);
          drawImg("mo_mug", 22 * TILE, 6 * TILE + 8, 10, 9);
        }} }});
      }} else if (f.kind === "water_disp") {{
        drawList.push({{ zY: f.zBaseY, draw: () => drawImg("mo_water_dispenser", 25 * TILE + 4, 2 * TILE + 12, 14, 30) }});
      }} else if (f.kind === "plant_big") {{
        drawList.push({{ zY: f.zBaseY, draw: () => drawImg("mo_plant_big", f.x, f.y, 24, 24) }});
      }} else if (f.kind === "trash") {{
        drawList.push({{ zY: f.zBaseY, draw: () => drawImg("mo_trash_bin", f.x, f.y, 11, 12) }});
      }}
    }}

    // Ghế tách 2 lớp khi quay lên (lớp dưới vẽ trước nhân vật, lưng ghế vẽ đè sau nhân vật)
    const chairUpImg = imgs["mo_chair_office_up"];
    for (const s of Object.values(SEATS)) {{
      drawList.push({{ zY: s.cy + 6, draw: () => drawImg(s.img, s.cx, s.cy, s.w, s.h) }});
      if (s.backClipH > 0) {{
        drawList.push({{ zY: s.seatPx[1] + 16, draw: () => {{
          if (chairUpImg && chairUpImg.complete && chairUpImg.naturalWidth > 0) {{
            ctx.drawImage(chairUpImg, 0, 0, s.w, s.backClipH, s.cx, s.cy, s.w, s.backClipH);
          }} else {{
            ctx.fillStyle = "#334155";
            ctx.fillRect(s.cx + 1, s.cy + 1, 12, 10);
          }}
        }} }});
      }}
    }}

    const walkFrame = Math.floor(nowMs / 100) % 6;
    const typeFrame = Math.floor(nowMs / 220) % 2;
    const idleFrame = reduceMotion ? 0 : Math.floor(nowMs / 900) % 2;
    for (const ag of Object.values(state.agents)) {{
      drawList.push({{ zY: ag.py + 14, draw: () => drawAgent(ag, walkFrame, typeFrame, idleFrame, nowMs) }});
    }}

    drawList.sort((a, b) => a.zY - b.zY);
    for (const item of drawList) item.draw();
    if (debugEnabled) drawDebugOverlay();
    updateOverlayPositions();
  }}

  function drawDebugOverlay() {{
    ctx.save();
    for (let y = 0; y < ROWS; y++) {{
      for (let x = 0; x < COLS; x++) {{
        if (solid[y][x]) {{
          ctx.fillStyle = "rgba(239, 68, 68, 0.22)";
          ctx.fillRect(x * TILE, y * TILE, TILE, TILE);
        }}
        ctx.strokeStyle = "rgba(255, 255, 255, 0.10)";
        ctx.lineWidth = 0.5;
        ctx.strokeRect(x * TILE, y * TILE, TILE, TILE);
      }}
    }}
    // (a) Footprint & lề đệm vật thể
    for (const f of FURNITURE) {{
      const [bx, by, bw, bh] = f.footprint;
      const p = f.pad || 0;
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 1;
      ctx.strokeRect(bx * TILE + 0.5, by * TILE + 0.5, bw * TILE - 1, bh * TILE - 1);
      if (p > 0) {{
        ctx.strokeStyle = "rgba(249, 115, 22, 0.7)";
        ctx.strokeRect(bx * TILE - p + 0.5, by * TILE - p + 0.5, bw * TILE + p * 2 - 1, bh * TILE + p * 2 - 1);
      }}
    }}
    // (c) Điểm neo ngồi, ô tiếp cận & hướng ngồi
    const dirVec = {{ down: [0, 6], up: [0, -6], left: [-6, 0], right: [6, 0] }};
    for (const s of Object.values(SEATS)) {{
      ctx.strokeStyle = "rgba(250, 204, 21, 0.45)";
      ctx.strokeRect(s.approach[0] * TILE + 2, s.approach[1] * TILE + 2, TILE - 4, TILE - 4);
      const sx = s.seatPx[0] + 8, sy = s.seatPx[1] + 12;
      ctx.fillStyle = "#facc15";
      ctx.fillRect(sx - 2, sy - 2, 4, 4);
      const [vx, vy] = dirVec[s.dir] || [0, 6];
      ctx.strokeStyle = "#facc15";
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.lineTo(sx + vx, sy + vy);
      ctx.stroke();
    }}
    // (b) Hộp chân nhân vật & (e) đường đi
    for (const ag of Object.values(state.agents)) {{
      if (ag.path && ag.path.length > 0) {{
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(ag.px + 8, ag.py + 12);
        for (const [px, py] of ag.path) ctx.lineTo(px * TILE + 8, py * TILE + 12);
        ctx.stroke();
      }}
      const [fx1, fy1, fx2, fy2] = getFootbox(ag.px, ag.py);
      ctx.strokeStyle = "#22d3ee";
      ctx.lineWidth = 1;
      ctx.strokeRect(Math.round(fx1), Math.round(fy1), Math.round(fx2 - fx1), Math.round(fy2 - fy1));
    }}
    ctx.restore();
  }}

  function drawAgent(ag, walkFrame, typeFrame, idleFrame, nowMs) {{
    const sheet = imgs[ag.id];
    const seat = ag.seatId ? SEATS[ag.seatId] : null;
    const isSeated = ag.seatPhase === "seated" && seat;

    let x = Math.round(ag.px) - 8;
    let y = Math.round(ag.py) - 16 + (isSeated ? (seat.sinkPx || 2) : 0);
    if (ag.status === "error" && !reduceMotion) {{
      x += Math.round(Math.sin(nowMs / 45) * 1.5);
    }} else if (ag.status === "working" && !reduceMotion && typeFrame === 1) {{
      y += 1;
    }} else if (isSeated && ag.status !== "working" && !reduceMotion && idleFrame === 1) {{
      y += 1;
    }}

    const dirBase = {{ down: 0, right: 6, up: 12, left: 18 }}[ag.dir] || 0;
    const frameCol = ag.status === "walking"
      ? dirBase + walkFrame
      : (ag.status === "working" ? dirBase + (typeFrame ? 1 : 0) : dirBase);

    if (sheet && sheet.complete && sheet.naturalWidth >= 768) {{
      const srcH = isSeated ? (seat.cropH || 28) : 32;
      ctx.drawImage(sheet, frameCol * 32, 0, 32, srcH, x, y, 32, srcH);
    }} else {{
      // Nhân vật pixel tự vẽ bằng fillRect khi thiếu sprite (có màu áo, đầu, mắt theo hướng, bước chân)
      const shirtColors = {{ pm: "#2563eb", designer: "#a855f7", dev: "#e2e8f0", tester: "#ea580c" }};
      const hairColors  = {{ pm: "#0f172a", designer: "#ea580c", dev: "#1e293b", tester: "#dc2626" }};
      const sx = x + 9, sy = y + 6;
      const step = ag.status === "walking" ? (walkFrame % 2) : 0;
      ctx.fillStyle = "rgba(0,0,0,0.28)";
      ctx.fillRect(sx + 1, sy + 21, 12, 3);
      // Chân
      ctx.fillStyle = "#1e3a8a";
      ctx.fillRect(sx + 3, sy + 16, 3, isSeated ? 3 : 5 + (step ? 1 : 0));
      ctx.fillRect(sx + 8, sy + 16, 3, isSeated ? 3 : 5 + (step ? 0 : 1));
      // Áo
      ctx.fillStyle = shirtColors[ag.id] || "#2563eb";
      ctx.fillRect(sx + 2, sy + 9, 10, 8);
      // Đầu & tóc
      ctx.fillStyle = "#fed7aa";
      ctx.fillRect(sx + 2, sy + 1, 10, 8);
      ctx.fillStyle = hairColors[ag.id] || "#0f172a";
      ctx.fillRect(sx + 2, sy, 10, ag.dir === "up" ? 8 : 3);
      if (ag.dir !== "up") {{
        ctx.fillStyle = "#0f172a";
        const ex = ag.dir === "left" ? 3 : (ag.dir === "right" ? 8 : 4);
        ctx.fillRect(sx + ex, sy + 5, 2, 2);
        if (ag.dir === "down") ctx.fillRect(sx + 8, sy + 5, 2, 2);
      }}
    }}

    if (ag.carry === "paper") {{
      ctx.fillStyle = "#ffffff"; ctx.fillRect(x + 21, y + 15, 6, 7);
      ctx.fillStyle = "#475569"; ctx.fillRect(x + 22, y + 17, 4, 1); ctx.fillRect(x + 22, y + 19, 3, 1);
    }} else if (ag.carry === "error") {{
      ctx.fillStyle = "#dc2626"; ctx.fillRect(x + 21, y + 14, 6, 8);
      ctx.fillStyle = "#ffffff"; ctx.fillRect(x + 23, y + 15, 2, 4); ctx.fillRect(x + 23, y + 20, 2, 1);
    }}
  }}

  function updateOverlayPositions() {{
    const rectW = canvas.clientWidth || W;
    const rectH = canvas.clientHeight || H;
    const sx = rectW / W;
    const sy = rectH / H;

    for (const ag of Object.values(state.agents)) {{
      const ref = domRefs[ag.id];
      const cx = (ag.px + 8) * sx;
      const topY = (ag.py - 15) * sy;
      const footY = (ag.py + 15) * sy;

      ref.tag.style.left = Math.round(cx) + "px";
      ref.tag.style.top = Math.min(rectH - 18, Math.round(footY)) + "px";

      let bText = "";
      let bCls = "bubble";
      if (ag.status === "error") {{
        bText = "! " + (ag.bubble || "Lỗi!");
        bCls = "bubble error";
      }} else if (ag.status === "done") {{
        bText = "✓ " + (ag.bubble || "Xong!");
        bCls = "bubble done";
      }} else if (ag.status === "waiting") {{
        bText = "... " + (ag.bubble || "Đang chờ");
        bCls = "bubble waiting";
      }} else if ((ag.status === "working" || ag.status === "idle" || ag.status === "walking") && ag.bubble) {{
        bText = ag.bubble;
      }}

      if (bText) {{
        bText = truncateWords(bText, 38);
        ref.bubble.className = bCls;
        ref.bubble.textContent = bText;
        ref.bubble.style.display = "block";
        const bw = Math.max(60, ref.bubble.offsetWidth || 120);
        const bh = Math.max(20, ref.bubble.offsetHeight || 24);
        const clampedX = Math.max(bw / 2 + 4, Math.min(rectW - bw / 2 - 4, Math.round(cx)));
        const clampedY = Math.max(bh + 6, Math.min(rectH - 12, Math.round(topY)));
        ref.bubble.style.left = clampedX + "px";
        ref.bubble.style.top = clampedY + "px";
      }} else {{
        ref.bubble.style.display = "none";
      }}
    }}

    // Chống chồng bong bóng: đẩy lệch theo trục Y nếu 2 hộp bao giao nhau
    const vis = Object.values(domRefs).filter(r => r.bubble.style.display !== "none");
    vis.sort((a, b) => parseFloat(a.bubble.style.top) - parseFloat(b.bubble.style.top));
    const placed = [];
    for (const r of vis) {{
      const bw = Math.max(60, r.bubble.offsetWidth || 120);
      const bh = Math.max(20, r.bubble.offsetHeight || 24);
      const cx = parseFloat(r.bubble.style.left) || 0;
      let cy = parseFloat(r.bubble.style.top) || 30;
      for (const p of placed) {{
        const overlapX = Math.abs(cx - p.cx) < (bw + p.bw) * 0.5 + 4;
        const overlapY = Math.abs(cy - p.cy) < (bh + p.bh) * 0.5 + 4;
        if (overlapX && overlapY) {{
          const upY = p.cy - (bh + p.bh) * 0.5 - 6;
          const downY = p.cy + (bh + p.bh) * 0.5 + 6;
          cy = upY >= bh + 6 ? upY : Math.min(rectH - 12, downY);
        }}
      }}
      r.bubble.style.top = Math.round(cy) + "px";
      placed.push({{ cx, cy, bw, bh }});
    }}
  }}

  let lastTs = performance.now();
  let lastDrawTs = lastTs;
  let lastRenderSig = "";
  let accum = 0;
  const FIXED_DT = 1 / 30;
  drawScene(lastTs);
  setInterval(() => {{
    if (!isPageVisible || !isInViewport) {{
      lastTs = performance.now();
      return;
    }}
    const now = performance.now();
    const dt = Math.min(0.1, (now - lastTs) / 1000);
    lastTs = now;
    accum += dt;
    let stepped = false;
    while (accum >= FIXED_DT) {{
      update(FIXED_DT);
      accum -= FIXED_DT;
      stepped = true;
    }}
    if (stepped) {{
      const ags = Object.values(state.agents);
      const anyWalking = ags.some(a => (a.path && a.path.length > 0) || a.seatPhase === "sliding" || a.seatPhase === "unseating");
      const sig = ags.map(a => `${{a.gx}},${{a.gy}},${{a.dir}},${{a.status}},${{a.seatPhase}},${{a.bubble}}`).join("|");
      if (anyWalking || sig !== lastRenderSig || (now - lastDrawTs) >= 240) {{
        lastRenderSig = sig;
        lastDrawTs = now;
        drawScene(now);
      }}
    }}
  }}, 33);

  window.__OFFICE_DEBUG = {{
    getAgents: () => Object.values(state.agents).map(a => ({{
      id: a.id, gx: a.gx, gy: a.gy, px: a.px, py: a.py, dir: a.dir,
      status: a.status, seatId: a.seatId, seatPhase: a.seatPhase,
      footbox: getFootbox(a.px, a.py),
      collides: collidesFurniture(a.px, a.py),
    }})),
    getFurniture: () => FURNITURE.map(f => ({{ id: f.id, footprint: f.footprint, pad: f.pad, zBaseY: f.zBaseY }})),
    getSeats: () => SEATS,
    setDebug: (v) => {{ debugEnabled = !!v; drawScene(performance.now()); }},
  }};
}})();
</script>
</body>
</html>
"""
