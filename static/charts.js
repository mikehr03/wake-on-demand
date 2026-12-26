"use strict";
// Small SVG charts for the statistics tab – no library, no build step.
// Colors come from CSS custom properties (--series-N, --ok, --bad, --seq-*), so
// light/dark themes swap in style.css only.

const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const W = 640, H = 220, PAD = { l: 40, r: 12, t: 12, b: 26 };
  let tip;

  function tooltip() {
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "chart-tip hidden";
      document.body.appendChild(tip);
    }
    return tip;
  }
  function showTip(evt, html) {
    const el = tooltip();
    el.innerHTML = html;
    el.classList.remove("hidden");
    const x = Math.min(evt.clientX + 14, window.innerWidth - el.offsetWidth - 8);
    const y = Math.max(8, evt.clientY - el.offsetHeight - 10);
    el.style.left = x + "px"; el.style.top = y + "px";
  }
  function hideTip() { tooltip().classList.add("hidden"); }

  function el(name, attrs = {}, parent) {
    const n = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (parent) parent.appendChild(n);
    return n;
  }

  // Top of the y axis so that the four grid steps are round numbers.
  function niceMax(v) {
    if (v <= 0) return 4;
    if (v >= 0.8 && v <= 4) return 4;
    const raw = v / 4, p = Math.pow(10, Math.floor(Math.log10(raw)));
    for (const m of (p >= 10 ? [1, 2, 2.5, 5, 10] : [1, 2, 3, 5, 10])) if (m * p >= raw && (m * p >= 1 || m * p * 4 >= v)) {
      const step = m * p < 1 && v >= 4 ? 1 : m * p;
      return step * 4;
    }
    return 40 * p;
  }
  const tickFmt = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));

  function frame(maxY, fmt) {
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img" });
    const ih = H - PAD.t - PAD.b;
    for (let i = 0; i <= 4; i++) {
      const y = PAD.t + ih - (ih * i) / 4;
      el("line", { x1: PAD.l, x2: W - PAD.r, y1: y, y2: y, class: i ? "grid" : "axis" }, svg);
      const t = el("text", { x: PAD.l - 6, y: y + 4, "text-anchor": "end", class: "tick" }, svg);
      t.textContent = tickFmt((maxY * i) / 4);
    }
    return svg;
  }

  function xLabels(svg, labels, step, fmtLabel) {
    const every = Math.ceil(labels.length / 8);
    labels.forEach((lab, i) => {
      const last = i === labels.length - 1;
      if (last ? (i % every) && (i % every) < every / 2 + 0.5 && labels.length > 8 : i % every) return;
      const t = el("text", { x: PAD.l + step * i + step / 2, y: H - 8, "text-anchor": "middle", class: "tick" }, svg);
      t.textContent = fmtLabel(lab);
    });
  }

  // Bars per day; series stacked bottom-up with a 2px surface gap.
  function bars(labels, series, { fmt = (v) => String(Math.round(v)), fmtLabel = (x) => x, unit = "", notes = {} } = {}) {
    const totals = labels.map((_, i) => series.reduce((a, s) => a + (s.values[i] || 0), 0));
    const maxY = niceMax(Math.max(0, ...totals));
    const svg = frame(maxY, fmt);
    const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
    const step = iw / labels.length, bw = Math.max(2, Math.min(22, step * 0.7));
    labels.forEach((lab, i) => {
      let y0 = PAD.t + ih;
      const x = PAD.l + step * i + (step - bw) / 2;
      const parts = [];
      series.forEach((s, si) => {
        const v = s.values[i] || 0;
        if (!v) return;
        const h = Math.max(1, (v / maxY) * ih - (parts.length ? 2 : 0));
        const top = y0 - h - (parts.length ? 2 : 0);
        const isTop = !series.slice(si + 1).some((o) => o.values[i]);
        const r = isTop ? Math.min(4, bw / 2, h) : 0;
        el("path", { d: roundTop(x, top, bw, h, r), fill: s.color, class: "bar" }, svg);
        parts.push(`<span class="sw" style="background:${s.color}"></span>${esc(s.name)}: <b>${fmt(v)}${unit}</b>`);
        y0 = top;
      });
      const dayNotes = notes[lab] || [];
      if (dayNotes.length) {   // a note on this day: dashed line and a marker on top
        const cx = PAD.l + step * i + step / 2;
        el("line", { x1: cx, x2: cx, y1: PAD.t + 6, y2: PAD.t + ih, class: "note-line" }, svg);
        el("circle", { cx, cy: PAD.t + 4, r: 4, class: "note-dot" }, svg);
      }
      const hit = el("rect", { x: PAD.l + step * i, y: PAD.t, width: step, height: ih, class: "hit" }, svg);
      const html = `<div class="tip-h">${esc(fmtLabel(lab, true))}</div>` + (parts.length ? parts.join("<br>") : "–") +
        dayNotes.map((n) => `<div class="tip-note">✎ ${esc(n)}</div>`).join("");
      hit.addEventListener("mousemove", (e) => showTip(e, html));
      hit.addEventListener("mouseleave", hideTip);
    });
    xLabels(svg, labels, step, fmtLabel);
    return svg;
  }

  function roundTop(x, y, w, h, r) {
    if (!r) return `M${x},${y + h}V${y}H${x + w}V${y + h}Z`;
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }

  // Dots over time (e.g. boot time per wake), one color per server.
  function dots(series, since, until, { fmt = (v) => v.toFixed(0), unit = "", fmtTime = (t) => t } = {}) {
    const all = series.flatMap((s) => s.points.map((p) => p[1]));
    const maxY = niceMax(Math.max(0, ...all));
    const svg = frame(maxY, fmt);
    const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
    const span = Math.max(1, until - since);
    series.forEach((s) => s.points.forEach(([t, v]) => {
      const cx = PAD.l + ((t - since) / span) * iw, cy = PAD.t + ih - (v / maxY) * ih;
      el("circle", { cx, cy, r: 4, fill: s.color, class: "dot" }, svg);
      const hit = el("circle", { cx, cy, r: 10, class: "hit" }, svg);
      const html = `<div class="tip-h">${esc(fmtTime(t))}</div><span class="sw" style="background:${s.color}"></span>${esc(s.name)}: <b>${fmt(v)}${unit}</b>`;
      hit.addEventListener("mousemove", (e) => showTip(e, html));
      hit.addEventListener("mouseleave", hideTip);
    }));
    return svg;
  }

  // Weekday × hour grid, one sequential hue.
  function heatmap(grid, dayNames, { label = (n) => String(n) } = {}) {
    const max = Math.max(1, ...grid.flat());
    const cw = 22, ch = 20, left = 34, top = 4;
    const svg = el("svg", { viewBox: `0 0 ${left + 24 * cw + 4} ${top + 7 * ch + 22}`, class: "chart heat", role: "img" });
    grid.forEach((row, d) => {
      const t = el("text", { x: left - 6, y: top + d * ch + ch / 2 + 4, "text-anchor": "end", class: "tick" }, svg);
      t.textContent = dayNames[d];
      row.forEach((n, h) => {
        const lvl = n ? Math.min(5, 1 + Math.floor((n / max) * 4.999)) : 0;
        const r = el("rect", { x: left + h * cw + 1, y: top + d * ch + 1, width: cw - 2, height: ch - 2, rx: 3,
          class: "cell", fill: `var(--seq-${lvl})` }, svg);
        r.addEventListener("mousemove", (e) => showTip(e, `<div class="tip-h">${esc(dayNames[d])} ${String(h).padStart(2, "0")}:00</div><b>${label(n)}</b>`));
        r.addEventListener("mouseleave", hideTip);
      });
    });
    for (let h = 0; h < 24; h += 3) {
      const t = el("text", { x: left + h * cw + cw / 2, y: top + 7 * ch + 16, "text-anchor": "middle", class: "tick" }, svg);
      t.textContent = String(h).padStart(2, "0");
    }
    return svg;
  }

  // Lines over labels (e.g. monthly boot time); gaps where a value is null.
  function lines(labels, series, { fmt = (v) => v.toFixed(1), fmtLabel = (x) => x, unit = "", notes = {} } = {}) {
    const all = series.flatMap((s) => s.values.filter((v) => v != null));
    const maxY = niceMax(Math.max(0, ...all));
    const svg = frame(maxY, fmt);
    const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
    const step = iw / labels.length;
    const X = (i) => PAD.l + step * i + step / 2, Y = (v) => PAD.t + ih - (v / maxY) * ih;
    series.forEach((s) => {
      let d = "", pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { pen = false; return; }
        d += `${pen ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; pen = true;
      });
      if (d) el("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", class: "line" }, svg);
      s.values.forEach((v, i) => { if (v != null) el("circle", { cx: X(i), cy: Y(v), r: 3.5, fill: s.color, class: "dot" }, svg); });
    });
    labels.forEach((lab, i) => {
      const parts = series.filter((s) => s.values[i] != null)
        .map((s) => `<span class="sw" style="background:${s.color}"></span>${esc(s.name)}: <b>${fmt(s.values[i])}${unit}</b>`);
      const dayNotes = notes[lab] || [];
      if (dayNotes.length) {   // a note on this day: dashed line and a marker on top
        const cx = PAD.l + step * i + step / 2;
        el("line", { x1: cx, x2: cx, y1: PAD.t + 6, y2: PAD.t + ih, class: "note-line" }, svg);
        el("circle", { cx, cy: PAD.t + 4, r: 4, class: "note-dot" }, svg);
      }
      const hit = el("rect", { x: PAD.l + step * i, y: PAD.t, width: step, height: ih, class: "hit" }, svg);
      const html = `<div class="tip-h">${esc(fmtLabel(lab, true))}</div>` + (parts.length ? parts.join("<br>") : "–") +
        dayNotes.map((n) => `<div class="tip-note">✎ ${esc(n)}</div>`).join("");
      hit.addEventListener("mousemove", (e) => showTip(e, html));
      hit.addEventListener("mouseleave", hideTip);
    });
    xLabels(svg, labels, step, fmtLabel);
    return svg;
  }

  // One day: a lane per server with awake bars, plus marks for wakes, sleeps and warnings.
  // rows: [{name, color, intervals: [[a, b]], marks: [{ts, kind, html}]}]
  function timeline(rows, start, end, { fmtClock = (t) => String(t) } = {}) {
    const lane = 34, left = 110, right = 12, top = 6;
    const w = W, h = top + rows.length * lane + 24;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart timeline", role: "img" });
    const iw = w - left - right, span = Math.max(1, end - start);
    const X = (t) => left + ((Math.min(end, Math.max(start, t)) - start) / span) * iw;
    for (let hr = 0; hr <= 24; hr += 3) {
      const x = left + (hr / 24) * iw;
      el("line", { x1: x, x2: x, y1: top, y2: top + rows.length * lane, class: hr % 24 ? "grid" : "axis" }, svg);
      const t = el("text", { x, y: h - 8, "text-anchor": "middle", class: "tick" }, svg);
      t.textContent = String(hr).padStart(2, "0") + ":00";
    }
    rows.forEach((r, i) => {
      const y = top + i * lane;
      const name = el("text", { x: left - 8, y: y + lane / 2 + 4, "text-anchor": "end", class: "tick lane-name" }, svg);
      name.textContent = r.name.length > 16 ? r.name.slice(0, 15) + "…" : r.name;
      el("rect", { x: left, y: y + 8, width: iw, height: lane - 16, rx: 4, class: "lane" }, svg);
      r.intervals.forEach(([a, b]) => {
        const x1 = X(a), x2 = Math.max(X(b), x1 + 2);
        const bar = el("rect", { x: x1, y: y + 8, width: x2 - x1, height: lane - 16, rx: 4, fill: r.color, class: "bar" }, svg);
        const mins = Math.round((b - a) / 60);
        const html = `<div class="tip-h">${esc(r.name)}</div>${esc(fmtClock(a))} – ${esc(fmtClock(b))} · <b>${mins >= 60 ? (mins / 60).toFixed(1) + " h" : mins + " min"}</b>`;
        bar.addEventListener("mousemove", (e) => showTip(e, html));
        bar.addEventListener("mouseleave", hideTip);
      });
      r.marks.forEach((m) => {
        const x = X(m.ts), cy = y + lane / 2;
        const cls = "mark " + m.kind;
        const shape = m.kind === "sleep"
          ? el("rect", { x: x - 4, y: cy - 4, width: 8, height: 8, rx: 1.5, class: cls }, svg)
          : m.kind === "warning"
            ? el("path", { d: `M${x},${cy - 6}L${x + 6},${cy + 5}H${x - 6}Z`, class: cls }, svg)
            : el("circle", { cx: x, cy, r: 5, class: cls }, svg);
        const hit = el("circle", { cx: x, cy, r: 10, class: "hit" }, svg);
        void shape;
        hit.addEventListener("mousemove", (e) => showTip(e, m.html));
        hit.addEventListener("mouseleave", hideTip);
      });
    });
    return svg;
  }

  function legend(series) {
    if (series.length < 2) return "";
    return `<div class="legend">${series.map((s) => `<span><span class="sw" style="background:${s.color}"></span>${esc(s.name)}</span>`).join("")}</div>`;
  }

  function table(head, rows) {
    return `<div class="table-wrap"><table class="table small"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${
      rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  const seriesColor = (i) => `var(--series-${(i % 8) + 1})`;

  return { bars, dots, heatmap, legend, table, seriesColor, hideTip, lines, timeline };
})();
