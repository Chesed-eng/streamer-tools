"use strict";

// ---------- 状态 ----------
let machines = [];
let usePolling = false;

// ---------- 工具 ----------
function $(sel) { return document.querySelector(sel); }
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
  });
}
function fmtTime(ms) {
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
function relTime(ms) {
  if (!ms) return "--";
  const diff = Date.now() - ms;
  if (diff < 1000) return "刚刚";
  if (diff < 60000) return Math.floor(diff / 1000) + " 秒前";
  return Math.floor(diff / 60000) + " 分钟前";
}

// ---------- 告警判定 ----------
function alertReasons(m) {
  const reasons = [];
  const gpu = m.gpu || {};
  const net = m.net || {};
  const vramTotal = gpu.mem_total_mb || 0;
  if (vramTotal && (gpu.mem_used_mb / vramTotal) >= 0.92) reasons.push("显存≥92%");
  if (gpu.util >= 90) reasons.push("GPU≥90%");
  if (m.mem >= 90) reasons.push("内存≥90%");
  if (m.cpu >= 90) reasons.push("CPU≥90%");
  if (m.stall === 1) reasons.push("卡顿-" + (m.stall_reason || "UNKNOWN"));
  if (m.hung && m.hung.length) reasons.push("窗口无响应");
  if (net.loss_pct >= 10) reasons.push("丢包 " + net.loss_pct + "%");
  if (net.ping_ms != null && net.ping_ms >= 150) reasons.push("延迟 " + net.ping_ms + "ms");
  if (m.disk_free_gb != null && m.disk_free_gb < 10) reasons.push("磁盘剩" + m.disk_free_gb + "G");
  if (gpu.temp != null && gpu.temp >= 85) reasons.push("GPU " + gpu.temp + "°C");

  const recent = m.recent_events || [];
  const down = recent.filter((e) => e.type === "proc_down" && Date.now() - e.ts < 600000).pop();
  if (down) reasons.push("进程退出:" + down.reason);
  if (m.online === false) reasons.push("离线");
  return reasons;
}
function isAlert(m) { return alertReasons(m).length > 0; }

// ---------- 卡片渲染 ----------
function gbPair(usedMb, totalMb) {
  const u = (usedMb || 0) / 1024;
  const t = (totalMb || 0) / 1024;
  if (!t) return u.toFixed(1) + "G";
  return u.toFixed(1) + "/" + t.toFixed(1) + "G";
}

function barHtml(label, val, pct) {
  const cls = pct >= 90 ? "high" : "";
  return `<div class="bar-row">
    <span class="bar-label">${esc(label)}</span>
    <div class="bar-track"><div class="bar-fill ${cls}" style="width:${Math.min(100, pct).toFixed(0)}%"></div></div>
    <span class="bar-val">${val} (${pct.toFixed(0)}%)</span>
  </div>`;
}

function renderCards() {
  const cards = $("#cards");
  const online = machines.filter((m) => m.online !== false);
  const alertCount = machines.filter(isAlert).length;
  $("#online-count").textContent = online.length;
  $("#alert-count").textContent = alertCount;

  const view = machines.map((m, i) => ({ m, i }))
    .sort((a, b) => (isAlert(b.m) ? 1 : 0) - (isAlert(a.m) ? 1 : 0));

  cards.innerHTML = view.map(({ m, i }) => {
    const gpu = m.gpu || {};
    const vramTotal = gpu.mem_total_mb || 0;
    const vramPct = vramTotal ? (gpu.mem_used_mb / vramTotal) * 100 : 0;
    const reasons = alertReasons(m);
    const alert = reasons.length > 0;

    let statusText = "正常";
    let statusCls = "";
    if (m.online === false) { statusText = "离线"; statusCls = "offline"; }
    else if (reasons.length) { statusText = reasons[0]; statusCls = "warn"; }

    const tags = (m.procs || []).map((p) =>
      `<span class="tag">${esc(p.name)} ${p.cpu.toFixed(0)}%</span>`).join("");
    const watchTags = (m.watch || []).map((w) => {
      if (w.running) return `<span class="tag watch" title="${esc(w.proc || "")} · 合计 ${w.rss_mb || 0}MB">${esc(w.name)}${w.count > 1 ? " ×" + w.count : ""}</span>`;
      if (w.seen === false) return `<span class="tag off" title="启动以来没见过这个程序的进程，可能没开或进程名不认识">${esc(w.name)} 未检测到</span>`;
      return `<span class="tag off">${esc(w.name)} 未运行</span>`;
    }).join("");

    const gpuBits = gpu.name
      ? `<span>GPU ${gpu.temp}°C</span><span>${gpu.power}W</span>`
      : "";

    const netBits = m.net
      ? `<span>↑${m.net.up_mbps} / ↓${m.net.down_mbps} Mbps</span><span>延迟 ${m.net.ping_ms == null ? "--" : m.net.ping_ms + "ms"}</span><span>丢包 ${m.net.loss_pct}%</span>`
      : "";


    return `<div class="card ${alert ? "alert" : ""}" data-i="${i}">
      <div class="card-head">
        <div>
          <div class="card-title">${esc(m.room || "未命名房间")}</div>
          <div class="card-host">${esc(m.host)}${m.label ? " · " + esc(m.label) : ""}${m.ver ? " · v" + esc(m.ver) : ""}</div>
        </div>
        <span class="status-badge ${statusCls}">${esc(statusText)}</span>
      </div>
      <div class="bars">
        ${barHtml("CPU", m.cpu.toFixed(0) + "%", m.cpu)}
        ${barHtml("内存", gbPair(m.mem_used_mb, m.mem_total_mb), m.mem)}
        ${gpu.name ? barHtml("GPU", gpu.util + "%", gpu.util) : ""}
        ${gpu.name && vramTotal ? barHtml("显存", gbPair(gpu.mem_used_mb, gpu.mem_total_mb), vramPct) : ""}
      </div>
      <div class="meta">
        ${gpuBits}
        ${m.disk_free_gb ? `<span>磁盘 ${m.disk_free_gb}GB 可用</span>` : ""}
      </div>
      <div class="meta">${netBits}</div>
      <div class="tags">${tags}${watchTags}</div>
      <div class="last-report">最后上报 ${relTime(m.ts_server)}</div>
    </div>`;
  }).join("");

  cards.querySelectorAll(".card").forEach((el) => {
    el.addEventListener("click", () => openDetail(parseInt(el.dataset.i, 10)));
  });
}

// ---------- 详情 ----------
function drawChart(canvas, series) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  const padL = 40, padR = 12, padT = 12, padB = 24;
  const colors = ["#8FA68E", "#C96B5E", "#7f97b8", "#c2a878"];
  const labels = ["CPU", "内存", "GPU", "显存"];

  let maxVal = 100;
  series.forEach((s) => s.data.forEach((v) => { if (v > maxVal) maxVal = v; }));
  maxVal = Math.max(100, Math.ceil(maxVal / 20) * 20);

  const plotW = W - padL - padR, plotH = H - padT - padB;
  const n = series[0].data.length;

  // 网格 + Y 轴
  ctx.strokeStyle = "#e5dfd3";
  ctx.fillStyle = "#8a847a";
  ctx.font = "11px sans-serif";
  for (let g = 0; g <= 4; g++) {
    const y = padT + plotH * (g / 4);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    const val = Math.round(maxVal * (1 - g / 4));
    ctx.fillText(String(val), 4, y + 4);
  }

  series.forEach((s, si) => {
    ctx.strokeStyle = colors[si];
    ctx.lineWidth = 2;
    ctx.beginPath();
    s.data.forEach((v, i) => {
      const x = padL + (n > 1 ? plotW * i / (n - 1) : 0);
      const y = padT + plotH * (1 - v / maxVal);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  });

  // 图例
  ctx.fillStyle = "#3A3733";
  ctx.font = "12px sans-serif";
  let lx = padL;
  series.forEach((s, si) => {
    ctx.fillStyle = colors[si];
    ctx.fillRect(lx, H - 16, 10, 10);
    ctx.fillStyle = "#3A3733";
    ctx.fillText(labels[si], lx + 14, H - 7);
    lx += 60;
  });
}

function openDetail(i) {
  const m = machines[i];
  if (!m) return;
  const key = (m.room || "") + "|" + (m.host || "");
  const panel = $("#detail");
  panel.innerHTML = `<div class="detail-panel">
    <div class="detail-head">
      <div class="detail-title">${esc(m.room || "未命名房间")} · ${esc(m.host)}</div>
      <div class="detail-actions">
        <button class="remove-btn" id="remove-machine">移除这台</button>
        <button class="close-btn" id="close-detail">关闭</button>
      </div>
    </div>
    <div class="section">
      <h3>最近 60 分钟趋势</h3>
      <canvas class="chart-canvas" id="chart" width="900" height="220"></canvas>
    </div>
    <div class="section">
      <h3>事件</h3>
      <div class="events-list" id="events">加载中…</div>
    </div>
    <div class="section">
      <h3>Top 进程</h3>
      <table class="proc-table">
        <thead><tr><th>名称</th><th>PID</th><th>CPU%</th><th>内存 MB</th></tr></thead>
        <tbody>${(m.procs || []).map((p) =>
          `<tr><td>${esc(p.name)}</td><td>${p.pid}</td><td>${p.cpu.toFixed(1)}</td><td>${p.rss_mb}</td></tr>`).join("")}</tbody>
      </table>
    </div>
    ${(m.gpu_procs || []).length ? `<div class="section">
      <h3>GPU 占用 Top（多引擎合计，最高 100%）</h3>
      <table class="proc-table">
        <thead><tr><th>名称</th><th>PID</th><th>GPU%</th></tr></thead>
        <tbody>${m.gpu_procs.map((p) =>
          `<tr><td>${esc(p.name)}</td><td>${p.pid}</td><td>${p.gpu}</td></tr>`).join("")}</tbody>
      </table>
    </div>` : ""}
  </div>`;
  panel.classList.remove("hidden");
  $("#close-detail").addEventListener("click", () => panel.classList.add("hidden"));
  $("#remove-machine").addEventListener("click", async () => {
    if (!confirm("移除「" + (m.room || "未命名房间") + "」？这台的历史数据会一起删掉。")) return;
    const res = await fetch("api/remove", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ machine: m.machine || key }),
    });
    if (!res.ok) { alert("移除失败，请刷新重试"); return; }
    panel.classList.add("hidden");
    machines = machines.filter((x) => x !== m);
    renderCards();
  });
  panel.addEventListener("click", (e) => {
    if (e.target === panel) panel.classList.add("hidden");
  });

  loadHistory(key);
  loadEvents(key);
}

async function loadHistory(key) {
  try {
    const res = await fetch("api/history?machine=" + encodeURIComponent(key) + "&minutes=60");
    const data = await res.json();
    const series = [
      data.map((d) => d.cpu),
      data.map((d) => d.mem),
      data.map((d) => d.gpu_util),
      data.map((d) => d.vram_total_mb ? (d.vram_used_mb / d.vram_total_mb) * 100 : 0),
    ].map((arr) => ({ data: arr }));
    const canvas = $("#chart");
    if (canvas) drawChart(canvas, series);
  } catch (e) { /* ignore */ }
}

const EVENT_NAMES = {
  stall: "卡顿", hung: "窗口无响应", proc_down: "进程退出",
  proc_up: "进程启动", stream_reconnect: "推流重连", vccam_off: "虚拟摄像头关闭",
};

async function loadEvents(key) {
  try {
    const res = await fetch("api/events?machine=" + encodeURIComponent(key) + "&limit=50");
    const data = await res.json();
    const box = $("#events");
    if (!box) return;
    box.innerHTML = data.length
      ? data.map((e) => `<div class="event-item">
          <span class="event-time">${fmtTime(e.ts)}</span>
          <span class="event-type">${esc(EVENT_NAMES[e.type] || e.type)}</span>
          <span>${esc(e.reason)}</span>
        </div>`).join("")
      : `<div class="event-item">暂无事件</div>`;
  } catch (e) { /* ignore */ }
}

// ---------- 数据获取 ----------
async function fetchState() {
  const res = await fetch("api/state");
  machines = await res.json();
  renderCards();
}

function connectSSE() {
  const es = new EventSource("api/stream");
  es.onmessage = (e) => {
    usePolling = false;
    machines = JSON.parse(e.data);
    renderCards();
  };
  es.onerror = () => {
    es.close();
    if (!usePolling) {
      usePolling = true;
      startPolling();
    }
  };
}

function startPolling() {
  const timer = setInterval(async () => {
    if (!usePolling) { clearInterval(timer); return; }
    try { await fetchState(); } catch (e) { /* ignore */ }
  }, 2000);
}

// ---------- 时钟 ----------
function tickClock() {
  $("#clock").textContent = fmtTime(Date.now());
}

// ---------- 启动 ----------
fetchState().catch(() => {});
connectSSE();
setInterval(tickClock, 1000);
tickClock();
