"use strict";

const $ = (id) => document.getElementById(id);

// All text goes through textContent: an imported scenario cannot inject HTML.
function make(tag, options = {}, ...children) {
  const element = document.createElement(tag);
  const { cls, ...props } = options;
  if (cls) element.className = cls;
  Object.assign(element, props);
  element.append(...children.filter((e) => e !== null && e !== undefined));
  return element;
}

function row(title, ...values) {
  return make("tr", {}, make("th", { scope: "row", textContent: title }),
    ...values.map((v) => make("td", {}, v instanceof Node ? v : String(v))));
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The Python program has stopped responding. Restart it, then reload the page.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function showError(message) {
  $("error").textContent = message ?? "";
  $("error").hidden = !message;
}

/* Calculator */

const KEYS = ["7", "8", "9", "÷", "C", "4", "5", "6", "×", "⌫", "1", "2", "3", "−", "(", "0", ".", "%", "+", ")", "^", "="];
let resultShown = false;

function setupCalculator() {
  const field = $("expression");
  for (const key of KEYS) {
    const cls = key === "=" ? "equals" : /[\d.]/.test(key) ? "" : "operation";
    const button = make("button", { type: "button", cls, textContent: key });
    if (key === "⌫") button.setAttribute("aria-label", "Delete the last character");
    if (key === "C") button.setAttribute("aria-label", "Clear all");
    if (key === "=") button.style.gridColumn = "span 4";
    button.addEventListener("click", () => press(key));
    $("keys").append(button);
  }
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); press("="); }
    else if (e.key === "Escape") press("C");
    else if (resultShown && /^[\d.(]$/.test(e.key)) field.value = "";
    if (e.key !== "Enter") resultShown = false;
  });
}

async function press(key) {
  const field = $("expression");
  if (key === "=") {
    const calculation = field.value;
    try {
      const { result } = await api("/api/calculate", { expression: calculation });
      field.value = result;
      $("note").textContent = `${calculation} =`;
      resultShown = true;
    } catch (error) {
      $("note").textContent = error.message;
      return;
    }
    // During a replay, the calculator keeps calculating without starting another one.
    if (current && !running) launch();
    return;
  }
  if (key === "C") field.value = "";
  else if (key === "⌫") field.value = field.value.slice(0, -1);
  else field.value = (resultShown && /[\d.(]/.test(key) ? "" : field.value) + key;
  resultShown = false;
  $("note").textContent = "";
}

/* Scenarios */

const MEASURES = [
  ["attempts", "Block attempts"],
  ["blocked_peak", "Unavailable files at peak"],
  ["blocked_after", "Unavailable files at the end"],
];
let catalog = [];
let current = null;   // { summary, request }
let replay = null;    // server response for the last launch
let timer = null;
let skip = null;
let next = null;
let running = false;

const defense = () => document.querySelector('input[name="defense"]:checked').value;

function choose(summary, request) {
  current = { summary, request };
  $("description").textContent = summary.description;
  showError();
  reset();
}

function reset() {
  replay = null;
  $("analysis").hidden = true;
  $("explanation").hidden = true;
  $("verdict").replaceChildren();
  $("journal").replaceChildren();
  $("tape-empty").hidden = false;
  $("files").replaceChildren(...current.summary.files.map((f) => {
    const element = make("li", {}, make("strong", { textContent: f.name, title: f.name }), make("span"));
    element.dataset.id = f.id;
    element.dataset.decoy = f.decoy ? "1" : "";
    return paint(element, f.state);
  }));
  const blocked = current.summary.files.filter((f) => f.state === "blocked").length;
  updateTally(blocked);
  showCounters(blocked, "", "");
  $("profile").replaceChildren(make("tr", {}, make("td", { colSpan: 2, textContent: "Nothing read yet." })));
  for (const [key] of MEASURES) {
    $(`actual-${key}`).textContent = "";
    $(`gap-${key}`).textContent = "";
  }
}

function paint(element, state) {
  element.classList.toggle("blocked", state === "blocked");
  element.lastChild.textContent = `${element.dataset.id}${element.dataset.decoy && " (decoy)"}: ${state}`;
  return element;
}

function updateTally(blocked) {
  const total = current.summary.files.length;
  $("tally").textContent = `Available: ${total - blocked}. Blocked: ${blocked}.`;
}

function showCounters(before, peak, after) {
  const total = current.summary.files.length;
  const available = (n) => (n === "" ? "" : total - n);
  $("counters").replaceChildren(
    row("Available", available(before), available(peak), available(after)),
    row("Blocked", before, peak, after),
  );
}

/* Replay */

async function launch() {
  showError();
  lock(true);
  try {
    const result = await api("/api/simulate", current.request);
    reset();
    replay = result;
  } catch (error) {
    showError(error.message);
    lock(false);
    return;
  }

  const { events } = replay.replays[defense()];
  let position = 0;
  const printNext = () => { apply(events[position]); position += 1; };
  const finish = () => {
    clearTimeout(timer);
    while (position < events.length) printNext();
    skip = null;
    next = null;
    lock(false);
    finishReplay();
  };

  const speed = $("speed").value;
  if (speed === "0") { finish(); return; }
  skip = finish;
  $("hint").hidden = true;
  $("controls").hidden = false;
  $("next").hidden = speed !== "step";

  if (speed === "step") {
    next = () => {
      const first = events[position];
      printNext();
      // Simultaneous restores form a single step: twelve clicks would teach nothing.
      while (first.action === "restore" && events[position]?.action === "restore"
        && events[position].t === first.t) printNext();
      explain(first);
      if (position === events.length) finish();
    };
    next();
    // Keeps the explanation and the files visible together during the steps.
    $("t-files").scrollIntoView();
    return;
  }

  const duration = Number(speed);
  const scale = duration / Math.max(events.at(-1).t, 1);
  // Simultaneous events are printed one after the other to stay readable.
  const pause = Math.min(60, duration / events.length);
  const advance = () => {
    printNext();
    if (position === events.length) { finish(); return; }
    const wait = (events[position].t - events[position - 1].t) * scale;
    timer = setTimeout(advance, Math.max(wait, pause));
  };
  advance();
}

function lock(active) {
  running = active;
  for (const id of ["scenario", "open", "speed"]) $(id).disabled = active;
  for (const radio of document.querySelectorAll('input[name="defense"]')) radio.disabled = active;
  for (const [key] of MEASURES) $(`predicted-${key}`).disabled = active;
  $("open").parentElement.classList.toggle("inactive", active);
  if (!active) {
    $("hint").hidden = false;
    $("controls").hidden = true;
  }
}

function apply(e) {
  $("tape-empty").hidden = true;
  const red = e.action === "alert" || (e.action === "block" && e.result === "success");
  const details = make("details", {},
    make("summary", {},
      make("span", { textContent: e.time.slice(11, 19) }),
      make("span", { cls: "what", textContent: `${e.action.replace("_", " ")} ${e.target}` }),
      make("span", { textContent: e.result })),
    make("div", { cls: "detail" },
      make("p", { textContent: `${e.id}. ${e.message}` }),
      e.technique && make("p", { textContent: `ATT&CK ${e.technique}` }),
      make("p", { textContent: `Previous ${e.previous.slice(0, 16)}…` }),
      make("p", { textContent: `Fingerprint ${e.fingerprint.slice(0, 16)}…` })));
  const element = make("li", { cls: red ? "red" : "" }, details);
  element.dataset.id = e.id;
  $("journal").append(element);
  $("tape").scrollTop = $("tape").scrollHeight;

  if ((e.action === "block" || e.action === "restore") && e.before !== e.after) {
    for (const f of $("files").children) if (f.dataset.id === e.target) paint(f, e.after);
    updateTally($("files").querySelectorAll(".blocked").length);
  }
}

function finishReplay() {
  const { counters } = replay.replays[defense()];
  showCounters(counters.blocked_before, counters.blocked_peak, counters.blocked_after);

  const reads = Object.entries(counters.entries_read);
  $("profile").replaceChildren(...(reads.length
    ? reads.map(([category, n]) => row(category, n === null ? "Category missing" : n))
    : [make("tr", {}, make("td", { colSpan: 2, textContent: "This scenario does not read the profile." }))]));

  for (const [key] of MEASURES) {
    const predicted = $(`predicted-${key}`).value;
    const correct = Number(predicted) === counters[key];
    $(`actual-${key}`).textContent = counters[key];
    $(`gap-${key}`).className = predicted === "" ? "" : correct ? "correct" : "wrong";
    $(`gap-${key}`).textContent = predicted === "" ? "No prediction" : correct ? "Correct" : `Off by ${Math.abs(counters[key] - predicted)}`;
  }

  $("analysis").hidden = false;
  compare();
  listTechniques();
  $("claim").value = counters.attempts;
}

/* Step-by-step mode: one explanation per event */

const RULES = {
  DECOY: "This file is a trap. Nobody has a reason to touch it, so the signal is very reliable.",
  BURST: "A person does not change this many files in a few seconds. This is the pace of a program.",
  ACCUMULATION: "A backup releases files once they are copied. Here they stay blocked: the attack is slow, but it gives itself away.",
  PROFILE: "This is suspicious, but a normal browser reads this data too. The defense warns without cutting off the machine, to avoid a false alarm.",
  RISK: "No rule was written for this case. The model learned from examples to recognize this behavior.",
};

function describe(e) {
  const legitimate = replay.scenario.kind === "legitimate";
  const blocked = $("files").querySelectorAll(".blocked").length;
  switch (e.action) {
    case "start":
      return legitimate
        ? ["A backup program starts", "This activity is normal. The defense does not know that, it only sees the events."]
        : ["The hidden program starts", "The victim thinks they only did a calculation. This is how a Trojan horse works: a useful tool that hides something else."];
    case "read_profile":
      return [`Reading the profile: ${e.target}`, {
        "success": "Many ransomware programs steal data before blocking files, to put more pressure on the victim.",
        "missing": "\"Missing\" means the category does not exist. That is not the same as a category that exists with 0 entries.",
        "denied": "The machine is isolated: the data theft is stopped too.",
      }[e.result]];
    case "block":
      return {
        "success": [`${e.target} becomes unavailable`, legitimate
          ? "The backup blocks the file while copying it. From the outside, this looks like the start of an attack."
          : `The state really changed. Unavailable files: ${blocked}.`],
        "no effect": [`Another attempt on ${e.target}, with no effect`, `An attempt is not an effect: one more attempt, but not one more file. The counter stays at ${blocked}.`],
        "denied": [`Attempt on ${e.target} denied`, legitimate
          ? "The defense got it wrong: it is stopping a normal activity."
          : "The machine is isolated. This attempt is counted, but the file stays available."],
        "unknown": [`${e.target} does not exist`, "The attempt is recorded in the journal, but no file changes state."],
      }[e.result];
    case "alert":
      return [`${e.target} alert`, RULES[e.target]];
    case "isolate":
      return ["The machine is isolated", "This is the incident response: cutting off the machine limits the damage. Files already blocked stay blocked until they are restored."];
    case "restore":
      return legitimate
        ? [`${e.target} is released`, "This is the difference with ransomware: a backup always gives the files back."]
        : ["The files are restored", `Each one returns to its initial state. Files still blocked: ${blocked}. The journal keeps the evidence of every return.`];
    default:
      return ["End of the simulation", "The journal is complete. Further down, compare the defenses and have the journal audited."];
  }
}

function explain(e) {
  const [title, why] = describe(e);
  $("explanation").hidden = false;
  $("explanation-title").textContent = title;
  $("explanation-what").textContent = `${e.id}, at ${e.t} s. ${e.message}`;
  $("explanation-why").textContent = why;
}

/* Comparing the defenses */

const DEFENSES = ["none", "simple", "advanced", "learned"];
const NAMES = { none: "No defense", simple: "Simple defense", advanced: "Advanced defense", learned: "Learned defense" };

function compare() {
  const perDefense = (measure) => DEFENSES.map((d) => measure(replay.replays[d]));
  const isolation = (r) => r.events.find((e) => e.action === "isolate");
  const legitimate = replay.scenario.kind === "legitimate";

  $("conclusion").textContent = DEFENSES.slice(1).map((d) => {
    const cutoff = isolation(replay.replays[d]);
    const total = replay.replays.none.audit.files_affected;
    const saved = total - replay.replays[d].audit.files_affected;
    if (legitimate) return `${NAMES[d]}: ${cutoff ? `false alarm, the activity is cut off at ${cutoff.t} s` : "no false alarm"}.`;
    return `${NAMES[d]}: ${cutoff ? `machine isolated at ${cutoff.t} s, ${saved} of ${total} files saved` : "no isolation"}.`;
  }).join(" ");

  $("comparison").replaceChildren(
    row("Distinct files blocked", ...perDefense((r) => r.audit.files_affected)),
    row("Block attempts", ...perDefense((r) => r.audit.attempts)),
    row("Denied attempts", ...perDefense((r) => r.events.filter((e) => e.action === "block" && e.result === "denied").length)),
    row("Rules fired", ...perDefense((r) => r.events.filter((e) => e.action === "alert").map((e) => e.target).join(", ") || "None")),
    row("Machine isolated", ...perDefense((r) => (isolation(r) ? `At ${isolation(r).t} s` : "No"))),
    row("Back to the initial state", ...perDefense((r) => (r.audit.initial_state_restored ? "Yes" : "No"))),
  );
  drawTimeline();
}

function buildSeries({ events, counters }) {
  let blocked = counters.blocked_before;
  const points = [[0, blocked]];
  for (const e of events) {
    if (e.action !== "block" && e.action !== "restore") continue;
    blocked += (e.after === "blocked") - (e.before === "blocked");
    points.push([e.t, blocked]);
  }
  return points;
}

/* Charts */

function svg(tag, attributs, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributs)) element.setAttribute(name, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

function placeTooltip(tooltip, x, width, text) {
  tooltip.hidden = false;
  tooltip.textContent = text;
  tooltip.style.left = `${x + tooltip.offsetWidth + 14 > width ? Math.max(0, x - tooltip.offsetWidth - 12) : x + 12}px`;
}

function drawTimeline() {
  const series = DEFENSES.map((d) => [d, buildSeries(replay.replays[d])]);
  const L = Math.max($("timeline").clientWidth, 260), H = 250, margin = { g: 30, d: 12, h: 10, b: 30 };
  const end = Math.max(...series.map(([, points]) => points.at(-1)[0]), 1) * 1.04;
  const high = Math.max(...series.flatMap(([, points]) => points.map((p) => p[1])), 1);
  const x = (t) => margin.g + (t / end) * (L - margin.g - margin.d);
  const y = (n) => H - margin.b - (n / high) * (H - margin.h - margin.b);

  const root = svg("svg", {
    viewBox: `0 0 ${L} ${H}`, role: "img",
    "aria-label": "Number of blocked files over time for each defense. The key values are in the table that follows.",
  });
  const stepY = Math.max(1, Math.ceil(high / 4));
  for (let n = 0; n <= high; n += stepY) {
    root.append(svg("line", { class: "grid", x1: margin.g, x2: L - margin.d, y1: y(n), y2: y(n) }),
      svg("text", { x: margin.g - 8, y: y(n) + 4, "text-anchor": "end" }, n));
  }
  const stepX = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1800, 3600, 7200, 14400].find((p) => end / p <= L / 90) ?? 28800;
  for (let t = 0; t <= end; t += stepX) {
    root.append(svg("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, `${t} s`));
  }
  // Decreasing widths: overlapping curves stay visible under one another.
  for (const [defense, points] of series) {
    const line = points.slice(1).map(([t, n]) => `H${x(t)}V${y(n)}`).join("");
    root.append(svg("path", { class: `curve ${defense}`, d: `M${x(0)} ${y(points[0][1])}${line}H${x(end)}` }));
  }

  const marker = svg("line", { class: "marker", y1: margin.h, y2: H - margin.b, visibility: "hidden" });
  const tooltip = make("div", { cls: "tooltip", hidden: true });
  root.append(marker);
  root.addEventListener("pointermove", (e) => {
    const frame = root.getBoundingClientRect();
    const t = Math.min(end, Math.max(0, ((e.clientX - frame.left - margin.g) / (L - margin.g - margin.d)) * end));
    marker.setAttribute("x1", x(t));
    marker.setAttribute("x2", x(t));
    marker.setAttribute("visibility", "visible");
    const values = series.map(([d, points]) => `${NAMES[d]}: ${points.findLast((p) => p[0] <= t)[1]}`);
    placeTooltip(tooltip, x(t), L, [`At ${Math.floor(t)} s, blocked files`, ...values].join("\n"));
  });
  root.addEventListener("pointerleave", () => { marker.setAttribute("visibility", "hidden"); tooltip.hidden = true; });
  $("timeline").replaceChildren(root, tooltip);
}

/* Benchmark */

let measurements = null;
const percent = (value) => `${Math.round(value * 100)}%`;
const interval = (m) => `${percent(m.rate)} (${Math.round(m.low * 100)} to ${Math.round(m.high * 100)})`;

async function measure(event) {
  event.preventDefault();
  $("measure").disabled = true;
  $("measure").textContent = "Measuring…";
  $("error-benchmark").hidden = true;
  try {
    measurements = await api("/api/benchmark", { count: Number($("count").value), seed: Number($("seed").value) });
    $("result-benchmark").hidden = false;
    showBenchmark();
  } catch (error) {
    $("error-benchmark").textContent = error.message;
    $("error-benchmark").hidden = false;
  } finally {
    $("measure").disabled = false;
    $("measure").textContent = "Measure the defenses";
  }
}

const settingLabel = (d, threshold) => (d === "learned" ? `risk ${percent(threshold)}` : `threshold ${threshold}`);

function showBenchmark() {
  const { curves, families, settings, model } = measurements;
  $("headline").textContent = Object.entries(settings).map(([d, threshold]) => {
    const point = curves[d].find((p) => p.threshold === threshold);
    return `${NAMES[d]}, ${settingLabel(d, threshold)}: ${percent(point.detection.rate)} of attacks detected, ${percent(point.false_alarms.rate)} false alarms.`;
  }).join(" ");
  $("families").replaceChildren(...families.map((f) => row(
    f.family, f.kind === "attack" ? "100%" : "0%", ...Object.keys(settings).map((d) => interval(f[d])),
  )));
  $("weight").replaceChildren(...model.map(({ variable, weight }) => row(
    variable[0].toUpperCase() + variable.slice(1),
    weight.toLocaleString("en", { maximumFractionDigits: 1, minimumFractionDigits: 1 }),
    Math.abs(weight) < 1 ? "Almost none" : weight > 0 ? "Raises the risk" : "Lowers the risk",
  )));
  $("thresholds").replaceChildren(...Object.entries(curves).flatMap(([d, points]) => points.map((p) => row(
    `${NAMES[d]}, ${settingLabel(d, p.threshold)}`, percent(p.detection.rate), percent(p.false_alarms.rate), percent(p.files_lost),
  ))));
  drawTradeoff();
}

function drawTradeoff() {
  const { curves, settings } = measurements;
  const L = Math.max($("tradeoff").clientWidth, 260), H = 330, margin = { g: 48, d: 20, h: 30, b: 46 };
  const x = (v) => margin.g + v * (L - margin.g - margin.d);
  const y = (v) => H - margin.b - v * (H - margin.h - margin.b);
  const root = svg("svg", {
    viewBox: `0 0 ${L} ${H}`, role: "img",
    "aria-label": "Share of files lost against share of false alarms, for each threshold. The values are in the threshold table.",
  });
  for (const v of [0, 0.25, 0.5, 0.75, 1]) {
    root.append(svg("line", { class: "grid", x1: x(0), x2: x(1), y1: y(v), y2: y(v) }),
      svg("text", { x: x(0) - 8, y: y(v) + 4, "text-anchor": "end" }, `${v * 100}%`),
      svg("text", { x: x(v), y: H - 26, "text-anchor": "middle" }, `${v * 100}%`));
  }
  root.append(svg("text", { x: 0, y: 14 }, "Files lost during attacks"),
    svg("text", { x: x(1), y: H - 6, "text-anchor": "end" }, "Legitimate activity wrongly cut off"));

  const tooltip = make("div", { cls: "tooltip", hidden: true });
  for (const [defense, points] of Object.entries(curves)) {
    const position = (p) => [x(p.false_alarms.rate), y(p.files_lost)];
    root.append(svg("path", { class: `curve ${defense}`, d: `M${points.map((p) => position(p).join(" ")).join("L")}` }));
    for (const p of points) {
      const [cx, cy] = position(p);
      root.append(svg("circle", { class: `point ${defense}`, cx, cy, r: p.threshold === settings[defense] ? 7 : 5 }));
      if (p.threshold === settings[defense]) {
        // The learned defense's label goes below its curve, which runs close to the advanced one.
        root.append(svg("text", { x: cx + 9, y: defense === "learned" ? cy + 44 : cy - 10 }, NAMES[defense]));
      }
      const target = svg("circle", { class: "target", cx, cy, r: 14 });
      target.addEventListener("pointerenter", () => placeTooltip(tooltip, cx, L, [
        `${NAMES[defense]}, ${settingLabel(defense, p.threshold)}`, `Attacks detected: ${percent(p.detection.rate)}`,
        `False alarms: ${percent(p.false_alarms.rate)}`, `Files lost: ${percent(p.files_lost)}`,
      ].join("\n")));
      target.addEventListener("pointerleave", () => { tooltip.hidden = true; });
      root.append(target);
    }
  }
  $("tradeoff").replaceChildren(root, tooltip);
}

/* ATT&CK techniques */

const TECHNIQUES = {
  "T1204.002": ["User Execution: Malicious File", "The calculator is the front for the trigger"],
  "T1555.003": ["Credentials from Web Browsers", "Reading the made-up credentials"],
  "T1539": ["Steal Web Session Cookie", "Reading the made-up cookies"],
  "T1217": ["Browser Information Discovery", "Reading the made-up history"],
  "T1486": ["Data Encrypted for Impact", "Changing \"available\" to \"blocked\", without encryption"],
};

function listTechniques() {
  const { events } = replay.replays[defense()];
  $("techniques").replaceChildren(...Object.entries(TECHNIQUES).flatMap(([id, [name, role]]) => {
    const total = events.filter((e) => e.technique === id).length;
    return total ? [row(id, name, role, total)] : [];
  }));
  if (!$("techniques").children.length) {
    $("techniques").append(make("tr", {}, make("td", { colSpan: 4, textContent: "None: this activity is legitimate." })));
  }
}

/* Audit and exports */

function showVerdict(report, { links = true, introduction } = {}) {
  const judgment = report.claim;
  const correct = report.intact && (!judgment || judgment.verdict === "confirmed");
  const box = make("div", { cls: correct ? "ok" : "ko" });
  box.append(make("p", {
    textContent: judgment ? `Claim ${judgment.verdict}` : report.intact ? "Journal is consistent" : "Journal rejected",
  }));
  if (introduction) box.append(make("p", { textContent: introduction }));
  if (judgment) box.append(make("p", { textContent: judgment.explanation }));
  for (const anomaly of report.anomalies.slice(0, 5)) box.append(make("p", { textContent: anomaly }));
  if (report.anomalies.length > 5) box.append(make("p", { textContent: `And ${report.anomalies.length - 5} more anomalies.` }));
  if (report.intact) {
    box.append(make("p", { textContent: "Valid seal: the journal really comes from this program." }));
    const evidence = (title, ids) => {
      const p = make("p", {}, `${title}: `);
      if (!ids.length) p.append("no event");
      for (const id of ids) {
        p.append(links ? make("button", { type: "button", cls: "evidence", textContent: id, onclick: () => cite(id) }) : `${id} `);
      }
      return p;
    };
    box.append(
      evidence("Actual state changes", Object.values(report.block_evidence).flat()),
      make("p", { textContent: `Back to the initial state: ${report.initial_state_restored ? "yes" : "no"}` }),
      evidence("Effective restores", report.restore_evidence),
    );
  }
  $("verdict").replaceChildren(box);
}

function cite(id) {
  for (const element of $("journal").children) {
    const vise = element.dataset.id === id;
    element.classList.toggle("cite", vise);
    element.firstChild.open = vise;
    if (vise) element.scrollIntoView({ block: "nearest" });
  }
}

async function attempt(action) {
  showError();
  try {
    await action();
  } catch (error) {
    $("verdict").replaceChildren(make("div", { cls: "ko" }, make("p", { textContent: error.message })));
  }
}

const currentJournal = () => {
  const { events, seal } = replay.replays[defense()];
  return { events, seal };
};

async function forge(forger) {
  const result = await api("/api/forge", { journal: currentJournal(), forger });
  const fooled = result.chain_only.intact;
  const outcome = (report) => (report.intact ? "Wrongly accepted" : "Forgery caught");
  const check = (title, report) => {
    const tableRow = row(title, outcome(report), report.anomalies[0] ?? "No visible anomaly");
    tableRow.children[1].className = report.intact ? "wrong" : "correct";
    return tableRow;
  };
  $("verdict").replaceChildren(make("div", { cls: "ko" },
    make("p", { textContent: fooled ? "The chain is fooled, the seal holds" : "The forgery is caught" }),
    make("p", { textContent: result.explanation }),
    make("table", {}, make("tbody", {},
      check("Fingerprint chain alone", result.chain_only),
      check("Chain and HMAC seal", result.chain_and_seal)))));
}

function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  make("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const exportName = (extension) =>
  `journal_${replay.scenario.id.replace(/[^\w-]+/g, "_")}_defense_${defense()}.${extension}`;

async function readJson(field) {
  const [file] = field.files;
  field.value = "";
  try {
    return JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
  } catch {
    throw new Error(`"${file.name}" is not a valid JSON file.`);
  }
}

/* Startup */

async function init() {
  setupCalculator();
  $("prediction").replaceChildren(...MEASURES.map(([key, title]) => {
    const field = make("input", { type: "number", min: 0, id: `predicted-${key}` });
    field.setAttribute("aria-label", `${title}, predicted`);
    return make("tr", {}, make("th", { scope: "row", textContent: title }), make("td", {}, field),
      make("td", { id: `actual-${key}` }), make("td", { id: `gap-${key}` }));
  }));

  $("skip").addEventListener("click", () => skip?.());
  $("next").addEventListener("click", () => next?.());
  $("scenario").addEventListener("change", (e) => {
    const choice = catalog[e.target.selectedIndex];
    choose(choice.summary, choice.request);
  });
  for (const radio of document.querySelectorAll('input[name="defense"]')) {
    // The journal on screen must always match the selected defense.
    radio.addEventListener("change", reset);
  }
  $("open").addEventListener("change", async (e) => {
    try {
      const scenario = await readJson(e.target);
      const { scenario: summary } = await api("/api/simulate", { scenario });
      catalog.push({ summary, request: { scenario } });
      $("scenario").append(new Option(`${summary.title} (imported)`));
      $("scenario").selectedIndex = catalog.length - 1;
      choose(summary, { scenario });
    } catch (error) {
      showError(error.message);
    }
  });
  $("audit").addEventListener("submit", (e) => {
    e.preventDefault();
    attempt(async () => showVerdict(await api("/api/audit", {
      journal: currentJournal(), claim: Number($("claim").value),
    })));
  });
  window.addEventListener("resize", () => { if (!$("analysis").hidden) drawTimeline(); if (measurements) drawTradeoff(); });
  for (const button of document.querySelectorAll(".forger")) {
    button.addEventListener("click", () => attempt(() => forge(button.dataset.forger)));
  }
  $("benchmark").addEventListener("submit", measure);
  $("open-journal").addEventListener("change", (e) => attempt(async () => {
    const name = e.target.files[0].name;
    showVerdict(await api("/api/audit", { journal: await readJson(e.target) }), {
      links: false, introduction: `Audited file: ${name}`,
    });
  }));
  $("export-json").addEventListener("click", () =>
    download(exportName("json"), JSON.stringify(currentJournal(), null, 2), "application/json"));
  $("export-csv").addEventListener("click", () => attempt(async () => {
    const { csv } = await api("/api/csv", { events: replay.replays[defense()].events });
    download(exportName("csv"), `\uFEFF${csv}`, "text/csv");
  }));

  try {
    catalog = (await api("/api/scenarios")).map((summary) => ({ summary, request: { id: summary.id } }));
    $("scenario").replaceChildren(...catalog.map(({ summary }) => new Option(summary.title)));
    choose(catalog[0].summary, catalog[0].request);
  } catch (error) {
    showError(error.message);
  }
}

init();
