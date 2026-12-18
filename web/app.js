"use strict";

const $ = id => document.getElementById(id);
const number = n => n.toLocaleString("en-US", {maximumFractionDigits: 2});
const labels = {pass:"Release", review:"Review", fail:"Hold", changed:"Changed action",
  stable:"Linked, same action", outside:"Unlinked", same:"Same action", different:"Different action"};
const colors = {pass:"#62856f", review:"#ae782b", fail:"#a64d43", changed:"#a46e25",
  stable:"#506e8d", outside:"#cdd4c9", same:"#cdd4c9", different:"#a46e25"};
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
    if (["verify", "replay", "optimize"].includes(op)) data.comparison = state.comparison;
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
    else if (op === "withdraw" || op === "compare" || op === "investigate") {
      $("outcome-title").focus({preventScroll:true});
      $("outcome-title").scrollIntoView({block:"nearest"});
    } else if (op === "optimize") {
      $("plan").querySelector("button")?.focus();
    }
  } catch (err) {
    $("error").textContent = "Request failed. " + err.message;
    $("error").hidden = false;
    $("status").textContent = "Unable to display the requested state.";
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
    if (t.parent != null) {
      const edge = node("span", branch ? "From R" + t.parent : "→", "edge");
      track.append(edge);
    }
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
  let tip = "";
  if (current !== timeline.at(-1).index) tip = "Viewing a past state. Your next edit will branch from R" + current + ".";
  else if (state.plan) tip = "Simulate an investigation result, then rewind to try a different outcome.";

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
      toggleMap(true);
      container.querySelectorAll(".name")[state.sources.indexOf(s)].focus({preventScroll:true});
    }, "name");
    trace.setAttribute("aria-pressed", s.name === focus);
    trace.setAttribute("aria-label", "Trace dependencies of " + s.name);
    const take = button(s.active ? "Withdraw" : "Withdrawn",
      () => request("withdraw", {source:s.name}), "withdraw");
    take.disabled = !s.active;
    if (s.name === "Atlas" && state.current === 0 && s.active) take.classList.add("primary");
    take.setAttribute("aria-label", take.textContent + " " + s.name);
    row.append(trace,take);
    item.append(row,node("span",number(s.count) + " linked decisions","code"));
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
        toggleMap(true);
        [...overlaps.children].find(el => el.dataset.pair === pair).focus({preventScroll:true});
      }, "overlap");
      link.dataset.pair = pair;
      link.setAttribute("aria-pressed", focus === pair);
      link.append(node("span",number(count),"code"));
      overlaps.append(link);
    }
  }
  $("focus").textContent = "Select a pair to highlight decisions linked to both sources.";
  $("map-filter").textContent = focus ? "Highlighting " + number(highlighted.size) +
    " decisions linked to " + focus + "." : "";
  $("map-filter").hidden = !focus;

}

function summary() {
  const {visited,nodes,elapsed_ms,replay,plan} = state;
  const target = $("summary");
  const actionCounts = {pass:0, review:0, fail:0};
  for (const action of state.actions) actionCounts[action]++;
  const step = state.timeline[state.current];
  const baseline = state.current === 0;
  const retained = [...affected].filter(i => !changed.has(i) && state.actions[i] === "pass");
  const metrics = baseline ? Object.entries(actionCounts) : [
    ["changed", changed.size], ["stable", affected.size-changed.size], ["outside", state.total-affected.size]
  ];
  const compare = state.comparison;
  const rows = compare ? [["different", comparison.size], ["same", state.total-comparison.size]] : metrics;
  const lead = compare ? number(comparison.size) + " decisions differ" :
    baseline ? number(state.total) + " payment decisions" :
    changed.size ? number(changed.size) + " decisions changed" : "No actions changed";
  const detail = compare ? "Comparing R" + state.current + " with R" + compare.index + ". Each revision keeps its own evidence." :
    baseline ? "All evidence sources are available. Try withdrawing Atlas." :
    step.label.startsWith("Withdraw ") ?
      number(affected.size) + " decisions linked to " + step.label.slice(9) + ". " +
        number(retained.length) + " releases still have enough evidence." :
      number(actionCounts.review) + " decisions are still in review.";
  const bar = node("div",null,"split");
  bar.setAttribute("aria-hidden","true");
  const counts = node("div",null,"metrics");
  for (const [key,count] of rows) {
    const segment = node("span");
    segment.style.flexGrow = count;
    segment.style.background = colors[key];
    if (count) bar.append(segment);
    const item = node("div",labels[key],"metric");
    item.append(node("strong",number(count)));
    counts.append(item);
  }
  target.replaceChildren(node("p",lead,"lead"),node("p",detail,"muted"),bar,counts);

  const samples = $("samples");
  samples.replaceChildren();
  const addSample = (label, index) => {
    if (index !== undefined && index >= 0) samples.append(button(label + " \u00b7 D" + index, () => inspect(index)));
  };
  if (compare) addSample("Inspect differing decision", compare.changed[0]);
  else if (baseline) addSample("Example release", state.actions.indexOf("pass"));
  else {
    const newlyReviewed = [...changed].find(i => state.actions[i] === "review");
    addSample(newlyReviewed === undefined ? "Changed decision" : "New review",
      newlyReviewed ?? state.changed[0]);
    if (step.label.startsWith("Withdraw ")) addSample("Release with backup", retained[0]);
  }

  const execution = $("execution");
  execution.replaceChildren(node("p",baseline ?
    "The compiled graph shares " + number(nodes) + " policy nodes across the portfolio." :
    "The incremental engine evaluated " + number(visited) + " of " + number(nodes) + " policy nodes for this update.","muted"));
  if (!baseline) execution.append(stats([
    ["Nodes skipped", number(nodes-visited) + " (" + number(100*(1-visited/nodes)) + "%)"],
    ["Measured update time", elapsed_ms.toFixed(3) + " ms"]
  ]));
  $("replayed").textContent = replay ? (replay.equal ? "Reference evaluator matched all " + number(state.total) + " actions" : "Reference evaluator found an action mismatch") +
    " \u00b7 " + replay.ms.toFixed(3) + " ms" : "";

  const next = $("plan");
  next.replaceChildren();
  $("optimize").hidden = Boolean(plan) || actionCounts.review === 0;
  if (!plan) {
    next.append(node("p", actionCounts.review ? number(actionCounts.review) + " open reviews. Find one check that can resolve several at once." :
      "No open reviews yet. Withdrawing evidence can make a decision uncertain.","muted"));
    return;
  }
  next.append(node("p","Verify " + plan.fact,"policy"),stats([
    ["Reviews this check could resolve", number(plan.count)],
    ["Expected to resolve", number(plan.expected)],
    ["Simulated cost", number(plan.cost) + " credits"]
  ]),node("p","Choose a simulated outcome for the payee check.","muted"));
  const results = node("div",null,"results");
  for (const [result,label] of [["positive","Confirmed"],["negative","Rejected"],["inconclusive","Inconclusive"]]) {
    results.append(button(label, () => request("investigate", {fact:plan.fact, result})));
  }
  next.append(results);
}

function toggleMap(open) {
  $("map-content").hidden = !open;
  $("toggle-map").setAttribute("aria-expanded",open);
  $("toggle-map").textContent = open ? "Hide map" : "Show map";
  if (open) paint();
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
    ctx.fillStyle = highlighted && !highlighted.has(i) ? "#e0e4dc" : colors[category(i)];
    ctx.fillRect(x,y,size,size);
    if (i === selected) {
      ctx.strokeStyle = "#202722";
      ctx.lineWidth = 1.3;
      ctx.strokeRect(x-1,y-1,size+2,size+2);
    }
  }
  showSelection();
}
function showSelection() {
  $("id").max = state.total - 1;
  $("id").value = selected;
  $("selected").textContent = "D" + selected + " \u00b7 " + labels[state.actions[selected]];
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
  const facts = node("table"), head = facts.createTHead().insertRow();
  const body = facts.createTBody();
  for (const label of ["Fact","Observed","References"]) {
    const cell = node("th",label);
    cell.scope = "col";
    head.append(cell);
  }
  for (const [key,entry] of Object.entries(r.facts)) {
    const tr = node("tr");
    for (const value of [key, entry.value ?? "unknown", entry.refs.map(ref => {
      const evidence = info.provenance.find(e => e.id === ref);
      return evidence ? ref + " (" + evidence.source + (evidence.origin && evidence.origin !== evidence.source ? " via " + evidence.origin : "") + ")" : ref;
    }).join(", ") || "No active evidence"])
      tr.append(node("td",String(value)));
    body.append(tr);
  }
  const policy = node("p","Release requires a verified payee and no device alert.","policy");
  target.replaceChildren(status, policy, facts);
  const explanations = [
    ["Enough to justify this action",r.support],
    ["Smallest set of facts whose removal could change it",r.cut],
    ["Unknowns that can change the action",r.pivotal],
    ["Actions still possible",info.alternatives.map(a => labels[a])]
  ];
  for (const [label,list] of explanations) {
    if (list.length) {
      const line = node("p");
      line.append(node("strong",label),node("br"),document.createTextNode(list.join(", ")));
      target.append(line);
    }
  }
  const changes = info.revisions.map(([revision,result]) => "Event batch " + revision + " \u00b7 " + labels[result]);
  if (changes.length) {
    const history = node("details");
    const list = node("ul");
    for (const change of changes) list.append(node("li",change));
    history.append(node("summary","Decision history"),list);
    target.append(history);
  }
  target.append(node("p","The independent check verifies the policy against recorded facts. Source accuracy remains an assumption.","muted"));
  const details = node("details");
  details.append(node("summary","Receipt, revisions and provenance"), node("pre",JSON.stringify(info,null,2)));
  target.append(details);
  $("receipt").showModal();
}
function render() {
  showSelection();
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
$("toggle-map").onclick = () => toggleMap($("map-content").hidden);
$("reset").onclick = () => $("reset-dialog").showModal();
$("confirm-reset").onclick = () => {
  $("reset-dialog").close();
  toggleMap(false);
  request("reset");
};
for (const key of ["optimize","replay"]) $(key).onclick = () => request(key);
request();
