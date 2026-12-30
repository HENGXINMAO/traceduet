const el = (id) => document.getElementById(id);
const report = JSON.parse(el("payload").textContent);
const { rows, parts, totals, delta } = report;
const sides = ["before", "after"];
const text = (tag, value = "", cls = "") => {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = cls;
  return node;
};
const fmt = (ns, signed = false) => {
  const ms = ns / 1e6;
  const value =
    ms !== 0 && Math.abs(ms) < 0.001
      ? Math.abs(ns) + " ns"
      : Number(Math.abs(ms).toFixed(3)).toLocaleString("en-US") + " ms";
  return (ms < 0 ? "−" : ms > 0 && signed ? "+" : "") + value;
};
const tone = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
const titles = {
  own: "Change in own time",
  overlap: "Effect of overlap",
  outside: "Outside-parent adjustment",
};
const d = el("delta");
d.textContent = fmt(delta, true);
d.className = tone(delta);
el("mode").textContent = report.failed_gates?.length
  ? "Gate failed"
  : sides.map((s) => rows.filter((r) => r[s]).length).join(" → ") + " spans";
el("privacy").textContent = report.names
  ? "Span names included"
  : "Span names masked";
function explain(values) {
  const { own, overlap, outside } = values;
  const changes = [own, overlap, outside].filter((n) => n !== 0).length;
  if (!changes) return "No change in the three timing components.";
  if (changes > 1)
    return "Several timing components changed. Select a span to inspect its share.";
  if (overlap)
    return overlap > 0
      ? "Lost overlap between sibling calls accounts for the increase."
      : "More overlap between sibling calls accounts for the reduction.";
  if (outside)
    return "The difference comes from child time outside parent intervals.";
  return own > 0
    ? "More time was spent outside recorded child calls."
    : "Less time was spent outside recorded child calls.";
}
el("verdict").textContent = explain(parts);
for (const [k, label] of Object.entries(titles)) {
  const line = text("div", "", "total");
  line.append(
    text("span", label),
    text("strong", fmt(parts[k], true), tone(parts[k])),
  );
  el("account").append(line);
}
el("baseline").textContent = "Before  " + fmt(totals.before.wall);
el("candidate").textContent = "After  " + fmt(totals.after.wall);
const warnings = [];
if (totals.before.outside || totals.after.outside)
  warnings.push(
    "Some children extend outside their parent. Check clock alignment and async work.",
  );
if (report.new_errors)
  warnings.push("New error spans: " + report.new_errors + ".");
if (report.failed_gates?.length)
  warnings.push("Failed checks: " + report.failed_gates.join(", ") + ".");
if (warnings.length) {
  el("warning").hidden = false;
  el("warning").textContent = warnings.join(" ");
}
let lo = 0,
  hi = 1;
for (const r of rows)
  for (const key of sides)
    if (r[key]) {
      const s = r[key];
      lo = Math.min(lo, s.start);
      hi = Math.max(hi, s.start + s.wall);
    }
const pct = (ns) => (100 * ns) / (hi - lo) + "%";
for (let i = 0; i <= 4; i++) {
  const tick = text("span", fmt(Math.round(lo + (i * (hi - lo)) / 4)));
  tick.style.left = i * 25 + "%";
  el("scale").append(tick);
}
let selected = rows.reduce(
  (best, r, i) =>
    Math.abs(r.contribution) > Math.abs(rows[best].contribution) ? i : best,
  0,
);
function show(index) {
  selected = index;
  const detail = el("detail");
  detail.replaceChildren();
  for (const b of el("rows").children)
    b.setAttribute("aria-pressed", String(Number(b.dataset.index) === index));
  if (index < 0) {
    detail.append(text("p", "No selection."));
    return;
  }
  const r = rows[index],
    state = text("div", "", "state");
  state.append(
    text("span", r.kind, "status"),
    text("span", r.change + " · #" + r.ordinal),
  );
  detail.append(text("h3", r.label), state);
  if (r.parent !== null) {
    const parent = text("button", "↑ " + rows[r.parent].label, "parent");
    parent.onclick = () => {
      el("filter").value = "all";
      el("query").value = "";
      selected = r.parent;
      draw();
      const button = el("rows").children[selected];
      button.focus();
      button.scrollIntoView({ block: "nearest" });
    };
    detail.append(parent);
  }
  function line(name, a, b) {
    const div = text("div", "", "split");
    div.append(text("span", name), text("span", a), text("span", b));
    detail.append(div);
  }
  line("Timing", "Before", "After");
  for (const [k, label] of Object.entries({
    start: "Start",
    wall: "Wall",
    own: "Own",
    overlap: "Overlap",
    outside: "Outside",
    status: "Status",
  })) {
    line(
      label,
      ...sides.map((s) =>
        !r[s] ? "—" : k === "status" ? r[s][k] : fmt(r[s][k]),
      ),
    );
  }
  const panel = text("div", "", "explain");
  panel.append(
    text(
      "strong",
      "Impact  " + fmt(r.contribution, true),
      tone(r.contribution),
    ),
  );
  const diff = (k) => (r.after?.[k] ?? 0) - (r.before?.[k] ?? 0);
  const effects = [
    ["Own time", diff("own")],
    ["Overlap effect", -diff("overlap")],
    ["Outside adjustment", -diff("outside")],
  ];
  const labels = effects
    .filter(([, v]) => v !== 0)
    .map(([k, v]) => k + " " + fmt(v, true));
  panel.append(
    text(
      "p",
      labels.length
        ? labels.join(" · ")
        : r.delta
          ? "The wall time changed in child calls. This row adds no separate impact."
          : "No change in this span’s timing components.",
    ),
  );
  detail.append(panel);
}
function draw() {
  const query = el("query").value.toLowerCase().trim(),
    mode = el("filter").value;
  const container = el("rows");
  container.replaceChildren();
  const visible = [];
  rows.forEach((r, i) => {
    if (!(r.label + " " + r.kind).toLowerCase().includes(query)) return;
    if (
      (mode === "impact" && !r.contribution) ||
      (mode === "errors" && !r.new_error) ||
      (mode === "edits" && r.change === "paired")
    )
      return;
    visible.push(i);
    const item = text("button", "", "row");
    item.dataset.index = i;
    const name = text("span", "", "label");
    name.style.paddingLeft = Math.min(5, r.depth) * 13 + "px";
    if (r.depth) name.append(text("span", "└", "branch"));
    name.append(document.createTextNode(r.label));
    if (r.ordinal > 1) name.append(text("span", "×" + r.ordinal, "mark"));
    if (r.change !== "paired" || r.new_error)
      name.append(
        text(
          "span",
          r.new_error ? "!" : r.change === "added" ? "+" : "−",
          "mark",
        ),
      );
    const lanes = text("span", "", "lanes");
    lanes.setAttribute("aria-hidden", "true");
    for (const side of sides)
      if (r[side]) {
        const s = r[side],
          bar = text(
            "span",
            "",
            "bar " + side + (s.status === "ERROR" ? " failed" : ""),
          );
        bar.style.left = pct(s.start - lo);
        bar.style.width = pct(s.wall);
        bar.title = side + " · " + fmt(s.wall);
        lanes.append(bar);
      }
    item.append(
      name,
      lanes,
      text("span", fmt(r.delta, true), "right " + tone(r.delta)),
      text("span", fmt(r.contribution, true), "right " + tone(r.contribution)),
    );
    item.title = r.kind + " · " + r.label + " · " + r.change;
    item.onclick = () => show(i);
    container.append(item);
  });
  el("count").textContent = visible.length + " / " + rows.length;
  el("empty").hidden = visible.length > 0;
  show(visible.includes(selected) ? selected : (visible[0] ?? -1));
}
el("query").oninput = draw;
el("filter").onchange = draw;
draw();
