// Small dependency-free SVG charts (bars and lines).
// Text uses text tokens (never the series colour); every mark has a hover <title>;
// values are also shown as direct labels, so colour never carries meaning alone.

const NS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

function svgRoot(container, height, label) {
  container.replaceChildren();
  const width = Math.max(280, Math.floor(container.clientWidth || 600));
  const svg = el("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", height, role: "img",
                          "aria-label": label, class: "chart" });
  container.append(svg);
  return { svg, width };
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v);
}

/** Horizontal bars. data: [{label, value, display?, tone?: "a"|"b"|"neg"|"muted"}]
 *  On narrow screens labels sit above their bar so long names are never cut off. */
export function hbar(container, data, { label = "Bar chart", format = (v) => v.toFixed(1), diverging = false } = {}) {
  const narrow = (container.clientWidth || 600) < 480;
  const rowH = narrow ? 46 : 30, top = 4;
  const height = top + data.length * rowH + 22;
  const { svg, width } = svgRoot(container, height, label);
  const labelW = narrow ? 0 : Math.min(240, Math.max(110, width * 0.36));
  const valueW = 56;
  const plotX = narrow ? 2 : labelW;
  const plotW = width - plotX - valueW - 8;
  const maxAbs = niceMax(Math.max(...data.map((d) => Math.abs(d.value)), 0.0001));
  const minV = diverging ? -maxAbs : 0;
  const x = (v) => plotX + ((v - minV) / (maxAbs - minV)) * plotW;
  const zero = x(0);
  // Zero line: one long line on wide screens; on narrow ones only beside each bar, so it never crosses label text.
  if (!narrow) svg.append(el("line", { x1: zero, x2: zero, y1: top, y2: height - 20, class: "axis" }));
  data.forEach((d, i) => {
    const y = top + i * rowH;
    const barY = narrow ? y + 20 : y + 6, barH = narrow ? 18 : rowH - 12;
    if (narrow) svg.append(el("line", { x1: zero, x2: zero, y1: barY - 2, y2: barY + barH + 2, class: "axis" }));
    if (narrow) svg.append(el("text", { x: plotX, y: y + 14, class: "tick" }, d.label));
    else svg.append(el("text", { x: labelW - 8, y: y + rowH / 2 + 4, "text-anchor": "end", class: "tick" }, d.label));
    const x0 = Math.min(zero, x(d.value)), w = Math.max(2, Math.abs(x(d.value) - zero));
    const tone = d.tone || (d.value < 0 ? "neg" : "a");
    const bar = el("rect", { x: x0, y: barY, width: w, height: barH, rx: 3, class: `mark mark-${tone}` });
    bar.append(el("title", {}, `${d.label}: ${d.display ?? format(d.value)}`));
    svg.append(bar);
    const after = d.value >= 0;
    svg.append(el("text", { x: after ? x0 + w + 6 : x0 - 6, y: barY + barH / 2 + 4,
                            "text-anchor": after ? "start" : "end", class: "value" }, d.display ?? format(d.value)));
  });
  svg.append(el("text", { x: plotX, y: height - 4, class: "tick" }, diverging ? format(-maxAbs) : "0"));
  svg.append(el("text", { x: plotX + plotW, y: height - 4, "text-anchor": "end", class: "tick" }, format(maxAbs)));
}

/** Vertical bars. data: [{label, value, display?}] */
export function vbar(container, data, { label = "Bar chart", height = 220, showValues = true, everyNthLabel = 1 } = {}) {
  const { svg, width } = svgRoot(container, height, label);
  const left = 36, bottom = 26, top = 18;
  const plotW = width - left - 8, plotH = height - bottom - top;
  const maxV = niceMax(Math.max(...data.map((d) => d.value), 1));
  const slot = plotW / data.length, barW = Math.max(3, Math.min(56, slot * 0.7));
  for (const t of [0, 0.5, 1]) {
    if (!Number.isInteger(maxV * t) && data.every((d) => Number.isInteger(d.value))) continue;  // counts: whole numbers only
    const y = top + plotH * (1 - t);
    svg.append(el("line", { x1: left, x2: width - 8, y1: y, y2: y, class: t === 0 ? "axis" : "grid" }));
    svg.append(el("text", { x: left - 6, y: y + 4, "text-anchor": "end", class: "tick" },
                  Number.isInteger(maxV * t) ? String(maxV * t) : (maxV * t).toFixed(1)));
  }
  data.forEach((d, i) => {
    const h = (d.value / maxV) * plotH;
    const x = left + i * slot + (slot - barW) / 2;
    const bar = el("rect", { x, y: top + plotH - h, width: barW, height: Math.max(h, d.value ? 2 : 0), rx: 3,
                             class: "mark mark-a" });
    bar.append(el("title", {}, `${d.label}: ${d.display ?? d.value}`));
    svg.append(bar);
    if (showValues && d.value) {
      svg.append(el("text", { x: x + barW / 2, y: top + plotH - h - 5, "text-anchor": "middle", class: "value" },
                    d.display ?? String(d.value)));
    }
    if (i % everyNthLabel === 0) {
      svg.append(el("text", { x: x + barW / 2, y: height - 8, "text-anchor": "middle", class: "tick" }, d.label));
    }
  });
}

/** Line with dots. data: [{label, value}] ; optional reference line {value, label}. */
export function line(container, data, { label = "Line chart", height = 220, min = 0, max = 100, reference } = {}) {
  const { svg, width } = svgRoot(container, height, label);
  const left = 36, right = 14, top = 14, bottom = 26;
  const plotW = width - left - right, plotH = height - top - bottom;
  const x = (i) => left + (data.length === 1 ? plotW / 2 : (i / (data.length - 1)) * plotW);
  const y = (v) => top + plotH * (1 - (v - min) / (max - min));
  for (const t of [min, (min + max) / 2, max]) {
    svg.append(el("line", { x1: left, x2: width - right, y1: y(t), y2: y(t), class: t === min ? "axis" : "grid" }));
    svg.append(el("text", { x: left - 6, y: y(t) + 4, "text-anchor": "end", class: "tick" }, String(t)));
  }
  if (reference) {
    svg.append(el("line", { x1: left, x2: width - right, y1: y(reference.value), y2: y(reference.value),
                            class: "reference" }));
    // label at the left end, away from the newest point's value label on the right
    svg.append(el("text", { x: left + 6, y: y(reference.value) - 5, class: "tick" }, reference.label));
  }
  if (data.length > 1) {
    const d = data.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
    svg.append(el("path", { d, class: "line" }));
  }
  data.forEach((p, i) => {
    const dot = el("circle", { cx: x(i), cy: y(p.value), r: 5, class: "dot" });
    dot.append(el("title", {}, `${p.label}: ${p.value.toFixed(1)}`));
    svg.append(dot);
  });
  const last = data[data.length - 1];
  if (last) {
    svg.append(el("text", { x: Math.min(x(data.length - 1), width - right), y: y(last.value) - 10,
                            "text-anchor": data.length > 1 ? "end" : "middle", class: "value" },
                  last.value.toFixed(1)));
    svg.append(el("text", { x: left, y: height - 8, class: "tick" }, data[0].label));
    if (data.length > 1) {
      svg.append(el("text", { x: width - right, y: height - 8, "text-anchor": "end", class: "tick" }, last.label));
    }
  }
}
