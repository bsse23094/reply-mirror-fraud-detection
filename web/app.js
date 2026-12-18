"use strict";

const $ = id => document.getElementById(id);
const number = n => n.toLocaleString("en-US", {maximumFractionDigits: 2});
const labels = {pass:"Release", review:"Review", fail:"Hold", changed:"Changed",
  stable:"Stable support", outside:"Outside", same:"Same", different:"Different"};
const colors = {pass:"#54caa2", review:"#ffc271", fail:"#ff819a", changed:"#ffc271",
  stable:"#80baff", outside:"#3b4858", same:"#3b4858", different:"#ffc271"};
let state, busy = false, mode = "actions", focus = null, selected = 0;
let changed, affected, comparison, highlighted, geometry;
const canvas = $("map");

function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function button(text, handler, cls) {
  const el = node("button", text, cls);
  el.onclick = handler;
  return el;
}
function stats(rows) {
  const list = node("dl");
  rows.forEach(([label, value]) => list.append(node("dt", label),node("dd",value)));
  return list;
}

async function request(op, args = {}) {
  if (busy) return;
  busy = true;
  $("error").hidden = true;
  $("work").setAttribute("aria-busy", "true");
  $("status").textContent = "Computing…";
  try {
    const res = await fetch(op ? "/api/action" : "/api/state", op ? {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({op,...args})
    } : {cache:"no-store"});
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || res.statusText);
    state = data;
    changed = new Set(state.changed);
    affected = new Set(state.affected);
    comparison = new Set(state.comparison?.changed);
    if (["withdraw","investigate","reset","rewind","compare"].includes(op)) {
      focus = null;
      selected = (op === "compare" ? state.comparison.changed : state.changed)[0] ?? 0;
      mode = state.current || state.comparison ? "impact" : "actions";
    }
    if (!state.current && !state.comparison) mode = "actions";
    if (op === "verify") selected = Number(args.id.slice(1));
    render();
    $("status").textContent = "Ready · revision " + state.current;
    if (op === "verify") showReceipt(state.proof);
  } catch (err) {
    $("error").textContent = "Request failed. " + err.message;
    $("error").hidden = false;
    $("status").textContent = "Check the local server.";
  } finally {
    busy = false;
    $("work").setAttribute("aria-busy", "false");
  }
}

function timeline() {
  const {current, timeline, comparison} = state;
  const step = timeline.find(t => t.index === current);
  $("revision").textContent = "R" + current;
  $("previous").disabled = step.parent == null;
  $("previous").onclick = () => request("rewind", {index:step.parent});
  const track = $("track"), select = $("compare-to");
  track.replaceChildren();
  select.replaceChildren();
  let active;
  for (const t of timeline) {
    const branch = t.parent != null && t.parent !== t.index - 1;
    if (t.parent != null) track.append(node("span", branch ? "↳ R" + t.parent + " →" : "→", "edge"));
    const item = button(t.label, () => request("rewind", {index:t.index}), "step" + (branch ? " branch" : ""));
    item.prepend(node("b", "R" + t.index));
    item.setAttribute("aria-current", t.index === current);
    if (t.index === current) active = item;
    else select.add(new Option("R" + t.index + " · " + t.label, t.index));
    track.append(item);
  }
  if (active) {
    const offset = active.getBoundingClientRect().left - track.getBoundingClientRect().left;
    if (offset < 0 || offset + active.offsetWidth > track.clientWidth)
      track.scrollLeft += offset - 12;
  }
  $("compare").disabled = select.disabled = select.options.length === 0;
  if (comparison) select.value = comparison.index;
  else if (step.parent != null) select.value = step.parent;
  let tip = "Withdraw Atlas to see how one source affects the portfolio.";
  if (comparison) tip = "R" + current + " vs R" + comparison.index + " · " +
    number(comparison.changed.length) + " decisions differ. The impact view highlights those actions.";
  else if (current !== timeline.at(-1).index) tip = "Viewing a past state. Your next edit will branch from R" + current + ".";
  else if (state.plan) tip = "Simulate an investigation result, then rewind to try a different outcome.";
  else if (current) tip = "Try a second withdrawal or find shared evidence. Select an earlier revision to branch.";
  $("hint").textContent = tip;
}

function sources() {
  const container = $("sources");
  container.replaceChildren();
  for (const s of state.sources) {
    const item = node("div", null, s.active ? "source" : "source off");
    const row = node("div", null, "row");
    const trace = button(s.name, () => {
      focus = focus === s.name ? null : s.name;
      sources();
      paint();
      container.querySelectorAll(".name")[state.sources.indexOf(s)].focus({preventScroll:true});
    }, "name");
    trace.setAttribute("aria-pressed", s.name === focus);
    trace.setAttribute("aria-label", "Trace dependencies of " + s.name);
    const take = button(s.active ? "Withdraw" : "Withdrawn",
      () => request("withdraw", {source:s.name}), "withdraw");
    take.disabled = !s.active;
    take.setAttribute("aria-label", take.textContent + " " + s.name);
    row.append(trace,take);
    const bar = node("div",null,"bar"), fill = node("i");
    fill.style.width = 100 * s.count / state.total + "%";
    bar.append(fill);
    item.append(row,node("span",number(s.count) + " linked decisions","code"),bar);
    container.append(item);
  }
  const links = state.sources.map(s => new Set(s.indices));
  const selectedSources = state.sources.map((s,i) => focus?.split(" + ").includes(s.name) ? i : -1)
    .filter(i => i >= 0);
  highlighted = selectedSources.length ? new Set([...links[selectedSources[0]]]
    .filter(id => selectedSources.every(i => links[i].has(id)))) : null;
  const overlaps = $("overlaps");
  overlaps.replaceChildren();
  for (let i = 0; i < links.length; i++) {
    for (let j = i + 1; j < links.length; j++) {
      const count = [...links[i]].filter(id => links[j].has(id)).length;
      if (!count) continue;
      const pair = state.sources[i].name + " + " + state.sources[j].name;
      const link = button(pair, () => {
        focus = focus === pair ? null : pair;
        sources();
        paint();
        [...overlaps.children].find(el => el.dataset.pair === pair).focus({preventScroll:true});
      }, "overlap");
      link.dataset.pair = pair;
      link.setAttribute("aria-pressed", focus === pair);
      link.append(node("span",number(count),"code"));
      overlaps.append(link);
    }
  }
  $("focus").textContent = focus ? focus + " dependencies highlighted. Select again to clear." :
    "Select a pair to highlight decisions linked to both sources.";
}

function summary() {
  const {visited,nodes,elapsed_ms,replay,plan} = state;
  const target = $("summary");
  target.replaceChildren();
  if (state.current) {
    const saved = node("div",null,"saving");
    saved.append(node("span", (nodes ? 100 * (1 - visited/nodes) : 0).toFixed(1) + "%","big"),
      "of nodes skipped");
    const breakdown = [];
    if (state.timeline[state.current].label.startsWith("Withdraw ")) {
      const retained = [...affected].filter(i => !changed.has(i) && state.actions[i] === "pass").length;
      breakdown.push(["Releases with backup", number(retained)]);
    }
    target.append(stats([["Potentially affected",number(affected.size)],
      ["Action unchanged",number(affected.size - changed.size)],
      ...breakdown, ["Action changed",number(changed.size)]]), saved,
      stats([["Nodes evaluated",number(visited) + " / " + number(nodes)],
        ["Update time",elapsed_ms.toFixed(3) + " ms"]]));
  } else {
    target.append(node("p", "The starting state has " + number(nodes) +
      " shared decision nodes. Withdraw a source to measure how much work the engine can skip.","sub"));
  }
  $("replayed").textContent = replay ? (replay.equal ? "All actions match" : "Action mismatch") +
    " · full replay " + replay.ms.toFixed(3) + " ms" : "";
  const next = $("plan");
  next.replaceChildren();
  $("optimize").hidden = Boolean(plan);
  const reviews = state.actions.filter(a => a === "review").length;
  $("optimize").disabled = reviews === 0;
  if (!plan) {
    next.append(node("p", reviews ? "Find one check that could resolve the most reviews across the portfolio." :
      "No open reviews. Withdraw a source to create uncertainty.", "sub"));
    return;
  }
  next.append(node("b",plan.fact),stats([["Linked reviews", number(plan.count)],
    ["Expected resolutions",number(plan.expected)], ["Cost", number(plan.cost) + " credits"]]),
    node("p","Simulate verification","sub"));
  for (const result of ["positive","negative","inconclusive"]) {
    next.append(button(result[0].toUpperCase()+result.slice(1),
      () => request("investigate", {fact:plan.fact, result})));
  }
}

function category(i) {
  if (mode === "actions") return state.actions[i];
  if (state.comparison) return comparison.has(i) ? "different" : "same";
  return changed.has(i) ? "changed" : affected.has(i) ? "stable" : "outside";
}
function legend() {
  const keys = mode === "actions" ? ["pass","review","fail"] :
    state.comparison ? ["different","same"] : ["changed","stable","outside"];
  $("legend").replaceChildren();
  for (const key of keys) {
    const item = node("span",labels[key],"key");
    item.style.setProperty("--dot",colors[key]);
    item.append(node("strong", number(state.actions.filter((_,i) => category(i) === key).length)));
    $("legend").append(item);
  }
  $("impact").disabled = !state.current && !state.comparison;
  for (const key of ["actions","impact"]) $(key).setAttribute("aria-pressed",key === mode);
}

function paint() {
  if (!state) return;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr,dpr);
  const columns = Math.max(1,Math.round(Math.sqrt(state.total * w / h)));
  const dx = (w-12) / columns, dy = (h-12) / Math.ceil(state.total / columns);
  geometry = {columns,dx,dy};
  const size = Math.max(1,Math.min(dx,dy) * .74);
  for (let i = 0; i < state.total; i++) {
    const x = 6 + ((i % columns) + .5) * dx - size/2;
    const y = 6 + (Math.floor(i/columns) + .5) * dy - size/2;
    ctx.fillStyle = highlighted && !highlighted.has(i) ? "#212a34" : colors[category(i)];
    ctx.fillRect(x,y,size,size);
    if (i === selected) {
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1.3;
      ctx.strokeRect(x-1,y-1,size+2,size+2);
    }
  }
  $("id").max = state.total-1;
  $("id").value = selected;
  $("selected").textContent = labels[state.actions[selected]];
}
function indexAt(e) {
  if (!geometry) return -1;
  const {columns,dx,dy} = geometry;
  const x = Math.floor((e.offsetX-6)/dx), y = Math.floor((e.offsetY-6)/dy);
  return x < 0 || y < 0 || x >= columns ? -1 : y*columns+x;
}
function inspect(i) {
  if (state && i >= 0 && i < state.total) request("verify", {id:"D"+i});
}
canvas.onpointermove = e => {
  const i = indexAt(e), tip = $("tooltip");
  tip.hidden = !state || i < 0 || i >= state.total;
  if (tip.hidden) return;
  tip.textContent = "D" + i + " · " + labels[state.actions[i]] +
    (mode === "impact" ? " · " + labels[category(i)] : "") +
    " · " + state.sources.filter(s => s.indices.includes(i)).map(s => s.name).join(" + ");
  tip.style.left = Math.max(0,Math.min(e.offsetX + 14, canvas.clientWidth-tip.offsetWidth-3))+"px";
  tip.style.top = (e.offsetY < 38 ? e.offsetY+12 : e.offsetY-34)+"px";
};
canvas.onpointerleave = () => $("tooltip").hidden = true;
canvas.onclick = e => inspect(indexAt(e));
canvas.onkeydown = e => {
  if (!geometry) return;
  const delta = {ArrowRight:1, ArrowLeft:-1, ArrowDown:geometry.columns, ArrowUp:-geometry.columns};
  if (e.key in delta) {
    e.preventDefault();
    selected = Math.max(0,Math.min(state.total-1,selected+delta[e.key]));
    paint();
  } else if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    inspect(selected);
  }
};
new ResizeObserver(paint).observe(canvas);

function showReceipt(info) {
  const {receipt:r, verified} = info;
  $("proof-title").textContent = r.id + " · " + labels[r.action];
  const target = $("proof");
  const status = node("p", verified ? "✓ Independently verified" : "Verification failed");
  status.style.color = verified ? "var(--accent)" : "var(--red)";
  const facts = node("table"), head = node("tr");
  for (const label of ["Fact","Observed","References"]) head.append(node("th",label));
  facts.append(head);
  for (const [key,entry] of Object.entries(r.facts)) {
    const tr = node("tr");
    for (const value of [key, entry.value ?? "unknown", entry.refs.join(", ") || "—"])
      tr.append(node("td",String(value)));
    facts.append(tr);
  }
  const chain = node("div", null, "chain");
  const sources = state.sources.filter(s => s.indices.includes(Number(r.id.slice(1))));
  const payee = Object.keys(r.facts).find(k => k.startsWith("payee/"));
  const links = node("div");
  for (const s of sources) {
    links.append(node("span", s.name + (s.active ? "" : " (off)"), s.active ? "" : "lost"));
  }
  if (info.provenance.some(e => e.source === "Investigator")) links.append(node("span","Investigator"));
  const gate = node("div");
  gate.append(node("span",payee), node("span","Requires no alert"));
  chain.append(links, node("b", "\u2192"), gate, node("b","AND"), node("strong", labels[r.action]));
  target.replaceChildren(status, chain, facts);
  for (const [label,list] of [["Minimum sufficient facts",r.support],["Smallest invalidating set",r.cut],
    ["Pivotal unknowns",r.pivotal],["Possible actions",info.alternatives.map(a => labels[a])]]) {
    if (list.length) {
      const line = node("p");
      line.append(node("strong",label),document.createTextNode(" · " + list.join(", ")));
      target.append(line);
    }
  }
  target.append(node("p","Verification checks the policy and supplied evidence. Source accuracy remains an assumption."));
  const details = node("details");
  details.append(node("summary","Receipt, revisions and provenance"), node("pre",JSON.stringify(info,null,2)));
  target.append(details);
  $("receipt").showModal();
}
function render() {
  $("total").textContent = number(state.total);
  timeline();
  sources();
  summary();
  legend();
  paint();
}
for (const key of ["actions","impact"]) $(key).onclick = () => {
  if (!state) return;
  mode = key;
  legend();
  paint();
};
$("help").onclick = () => $("guide").showModal();
document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest("dialog").close());
$("compare").onclick = () => request("compare",{index:Number($("compare-to").value)});
$("lookup").onsubmit = e => { e.preventDefault(); inspect(Number($("id").value)); };
for (const key of ["reset","optimize","replay"]) $(key).onclick = () => request(key);
request();
