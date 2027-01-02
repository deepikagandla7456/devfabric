"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const {
  analyzeCode,
  detectLanguage,
  formatReportMarkdown,
} = require("../src/offlineAnalyzer");

test("detectLanguage maps common extensions", () => {
  assert.equal(detectLanguage("src/app.py"), "python");
  assert.equal(detectLanguage("src/index.tsx"), "typescript");
  assert.equal(detectLanguage("lib/util.mjs"), "javascript");
  assert.equal(detectLanguage("main.go"), "go");
  assert.equal(detectLanguage("README"), "python");
});

test("analyzeCode detects Python issues offline", () => {
  const code = [
    "def run(items=[]):",
    "    if items == None:",
    "        print('empty')",
    "    try:",
    "        return eval('1')",
    "    except:",
    "        pass",
    "    # TODO: refactor",
  ].join("\n");

  const report = analyzeCode(code, "python");
  assert.equal(report.mode, "offline");
  assert.equal(report.language, "python");

  const rules = new Set(report.findings.map((f) => f.rule_id));
  assert.ok(rules.has("python.mutable-default"));
  assert.ok(rules.has("python.none-comparison"));
  assert.ok(rules.has("python.print-call"));
  assert.ok(rules.has("python.eval-exec"));
  assert.ok(rules.has("python.bare-except"));
  assert.ok(rules.has("python.silent-except"));
  assert.ok(rules.has("common.marker-todo"));
  assert.equal(report.severity_counts.error, 1);
});

test("analyzeCode detects JS/TS issues and formats Markdown report", () => {
  const code = [
    "var count = 0;",
    "if (count == 1) {",
    "  console.log(count);",
    "}",
    "if (count == null) {}",
  ].join("\n");

  const report = analyzeCode(code, "javascript");
  const rules = new Set(report.findings.map((f) => f.rule_id));
  assert.ok(rules.has("javascript.var-declaration"));
  assert.ok(rules.has("javascript.loose-equality"));
  assert.ok(rules.has("javascript.console-log"));

  const looseFindings = report.findings.filter((f) => f.rule_id === "javascript.loose-equality");
  assert.equal(looseFindings.length, 1); // == null is preserved

  const md = formatReportMarkdown(report, "src/example.js");
  assert.ok(md.includes("# DevFabric Offline Analysis Report"));
  assert.ok(md.includes("src/example.js"));
  assert.ok(md.includes("javascript.var-declaration"));
});
