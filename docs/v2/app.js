"use strict";

const $ = id => document.getElementById(id);
const write = (id, text) => { $(id).textContent = text; };
const gate = window.WBOGate;
const examples = window.WBOExamples;
const issueNames = {
  invalid_expected: "Invalid expected ID", duplicate_expected: "Duplicate expected ID",
  invalid_row: "Invalid record", unknown_id: "Unexpected ID",
  conflicting_duplicate: "Conflicting duplicate", missing: "Missing record",
  empty_expected: "Empty expected list"
};
let example = examples[0], missing = true;

function format(sum, count, unit) {
  if (sum === null || count === null) return "Blocked";
  if (!count) return "No data";
  if (unit === "rate") return Number((100 * sum / count).toFixed(1)) + "%";
  if (unit === "money") return "$" + (sum / 100).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  return sum.toLocaleString("en-US");
}

function cell(row, text, className, tag = "td") {
  const el = document.createElement(tag);
  el.textContent = text;
  if (className) el.className = className;
  if (tag === "th") el.scope = "row";
  row.append(el);
  return el;
}

function demoRows() {
  return example.rows.filter(row => !missing || row[0] !== example.missing);
}

function demoValue(value) {
  if (example.unit === "money") return format(Number(value), 1, "money");
  if (example.kind === "rate") {
    if (example.key === "telemetry") return value === "1" ? "Failed" : "Successful";
    return value === "1" ? "On time" : "Late";
  }
  return value + " units";
}

function renderDemo() {
  const rows = demoRows();
  const result = gate.check(example.expected, rows, example.kind);
  const observed = new Map(rows);
  const blocked = result.checked_sum === null;
  const truth = example.rows.reduce((sum, row) => sum + Number(row[1]), 0);
  write("question", example.question);
  write("person", example.metric + " · Synthetic example");
  write("record-heading", example.entity + " ID");
  $("demo-rows").replaceChildren();
  for (const id of example.expected) {
    const row = document.createElement("tr");
    const absent = !observed.has(id);
    row.classList.toggle("missing-row", absent);
    cell(row, id, "mono", "th");
    cell(row, "Expected", "expected-value");
    cell(row, absent ? "Missing" : demoValue(observed.get(id)), absent ? "missing-value bad" : "received-value");
    $("demo-rows").append(row);
  }
  write("demo-expected", result.expected + " expected");
  write("demo-received", result.received + " received");
  write("demo-gap", result.counts.missing ? result.counts.missing + " missing" : "All matched");
  $("demo-gap").className = blocked ? "bad" : "good";
  write("plain", format(result.plain_sum, result.plain_count, example.unit));
  write("plain-why", example.kind === "rate"
    ? result.plain_sum + " of " + result.plain_count + " reported " + (example.key === "telemetry" ? "failed" : "on time")
    : result.plain_count + " reported " + example.entity.toLowerCase() + "s");
  $("demo-decision").classList.toggle("blocked", blocked);
  $("demo-decision").classList.toggle("complete", !blocked);
  write("checked", blocked ? "Report blocked" : format(result.checked_sum, result.checked_count, example.unit));
  write("checked-why", blocked ? example.missing + " is missing. Do not publish the number." : "Every expected ID is present and consistent. The check passes.");
  $("truth").replaceChildren();
  const label = document.createElement("span"), total = document.createElement("strong");
  label.textContent = "Actual " + example.metric.toLowerCase() + " (simulation only)";
  total.textContent = format(truth, example.rows.length, example.unit);
  $("truth").append(label, total);
  write("problem", blocked ? example.problem : "All expected records have arrived.");
  write("demo-expected-csv", ["id", ...example.expected].join("\n"));
  write("demo-received-csv", ["id,value", ...rows.map(row => row.join(","))].join("\n"));
  write("demo-json", JSON.stringify(result, null, 2));
  write("restore", (missing ? "Restore missing " : "Remove ") + example.entity.toLowerCase() + (missing ? " →" : " again"));
  write("explanation", blocked ? "The expected list reveals the missing ID, not its value. The actual answer is known here only because the example is simulated." : "Both inputs agree. The checker can report the calculated value, but cannot independently verify that the source values are true.");
}
for (const item of examples) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = item.name;
  button.dataset.key = item.key;
  button.addEventListener("click", () => {
    example = item;
    missing = true;
    for (const b of $("scenarios").children) b.setAttribute("aria-pressed", String(b.dataset.key === item.key));
    renderDemo();
  });
  button.setAttribute("aria-pressed", String(item === example));
  $("scenarios").append(button);
}
$("restore").addEventListener("click", () => { missing = !missing; renderDemo(); });
renderDemo();

// Uploaded text is retained exactly (including BOM and CRLF) until manually edited.
// Each field has its own revision; a superseded asynchronous file read cannot win.
const sources = {
  expected: {revision: 0, raw: null, pending: false, error: false},
  received: {revision: 0, raw: null, pending: false, error: false}
};
let generation = 0, checkedSnapshot = null;

function invalidate(message = "Inputs changed. Check the records to see the new result.") {
  generation++;
  checkedSnapshot = null;
  $("custom-output").hidden = true;
  write("custom-state", message);
  write("error", "");
  write("receipt-status", "");
  $("download-receipt").disabled = false;
}
function updateRunButton() {
  $("run-check").disabled = Object.values(sources).some(source => source.pending || source.error);
}
function editSource(key, text) {
  const source = sources[key];
  source.revision++;
  source.raw = null;
  source.pending = false;
  source.error = false;
  $(key + "-file").value = "";
  if (text !== undefined) $(key + "-input").value = text;
  write(key + "-status", "");
  updateRunButton();
  invalidate();
}
for (const [key, source] of Object.entries(sources)) {
  $(key + "-input").addEventListener("input", () => editSource(key));
  $(key + "-file").addEventListener("change", async () => {
    const f = $(key + "-file").files[0];
    if (!f) return;
    const revision = ++source.revision;
    source.raw = null;
    source.pending = true;
    source.error = false;
    $(key + "-input").value = ""; // never reuse an old value after a failed replacement
    invalidate("Reading " + key + " file…");
    write(key + "-status", "Reading " + f.name + "…");
    updateRunButton();
    try {
      if (f.size > 2000000) throw new Error("File exceeds 2 MB.");
      const text = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(await f.arrayBuffer());
      if (source.revision !== revision) return;
      source.raw = text;
      $(key + "-input").value = text;
      write(key + "-status", f.name + " loaded. Check records when ready.");
    } catch (error) {
      if (source.revision !== revision) return;
      source.error = true;
      write(key + "-status", "Could not load " + f.name + ". " + error.message + " Choose another file or paste text.");
    } finally {
      if (source.revision === revision) {
        source.pending = false;
        updateRunButton();
        invalidate(source.error ? "File not loaded. Replace it before checking." : "File loaded. Check records when ready.");
      }
    }
  });
}
$("metric-kind").addEventListener("change", () => invalidate());
$("use-example").addEventListener("click", () => {
  editSource("expected", ["id", ...example.expected].join("\n"));
  editSource("received", ["id,value", ...demoRows().map(row => row.join(","))].join("\n"));
  $("metric-kind").value = example.kind;
  write("custom-state", "Example copied. Check records to see the result.");
  $("expected-input").focus({preventScroll: true});
});
function submitted(key) { return sources[key].raw ?? $(key + "-input").value; }

function renderCheck(result, kind) {
  const blocked = result.checked_sum === null;
  write("custom-state", blocked ? "Report blocked — inspect the issues below." : "Completeness check passed.");
  write("custom-plain", format(result.plain_sum, result.plain_count, kind));
  write("custom-number", format(result.checked_sum, result.checked_count, kind));
  write("custom-reason", blocked ? "No checked number produced." : "One value per expected ID.");
  $("custom-decision").classList.toggle("blocked", blocked);
  $("custom-decision").classList.toggle("complete", !blocked);
  for (const [id, key] of [["expected-count","expected"],["received-count","received"],["matched-count","matched"],["duplicates-count","duplicates"]]) {
    write(id, result[key].toLocaleString("en-US"));
  }
  const entries = Object.entries(result.counts).filter(([, count]) => count > 0);
  $("issues").hidden = !entries.length;
  $("issue-counts").replaceChildren();
  $("issue-rows").replaceChildren();
  for (const [code, count] of entries) {
    const li = document.createElement("li");
    li.textContent = issueNames[code] + ": " + count.toLocaleString("en-US");
    $("issue-counts").append(li);
  }
  for (const issue of result.evidence) {
    const row = document.createElement("tr");
    cell(row, issueNames[issue.kind]);
    cell(row, issue.id || "—", "mono");
    const expected = issue.kind === "missing" || issue.kind.includes("expected");
    cell(row, (expected ? "Expected" : "Received") + (issue.line ? ", line " + issue.line : " list"));
    $("issue-rows").append(row);
  }
  const total = entries.reduce((n, [, count]) => n + count, 0);
  write("evidence-limit", "Showing " + result.evidence.length + " of " + total + " blocking issues. Counts include all issues.");
  $("custom-output").hidden = false;
}

$("check-form").addEventListener("submit", event => {
  event.preventDefault();
  if (Object.values(sources).some(source => source.pending || source.error)) return;
  invalidate("Checking records…");
  const snapshot = {expected: submitted("expected"), received: submitted("received"), kind: $("metric-kind").value};
  try {
    const result = gate.run(snapshot.expected, snapshot.received, snapshot.kind);
    checkedSnapshot = snapshot;
    renderCheck(result, snapshot.kind);
  } catch (error) {
    write("custom-state", "Input rejected — no checked result.");
    write("error", error.message);
  }
});
$("download-receipt").addEventListener("click", async () => {
  if (!checkedSnapshot) return;
  const snapshot = checkedSnapshot;
  const revision = generation;
  $("download-receipt").disabled = true;
  write("receipt-status", "Preparing receipt…");
  try {
    const audit = await gate.receipt(snapshot.expected, snapshot.received, snapshot.kind);
    if (revision !== generation) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(audit, null, 2) + "\n"], {type: "application/json"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = "wrong-by-one-receipt.json";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    write("receipt-status", "Receipt downloaded.");
  } catch (error) {
    if (revision === generation) write("receipt-status", error.message);
  } finally {
    if (revision === generation) $("download-receipt").disabled = false;
  }
});
