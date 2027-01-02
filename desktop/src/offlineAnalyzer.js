"use strict";

const EXTENSION_LANGUAGES = {
  ".py": "python",
  ".js": "javascript",
  ".jsx": "javascript",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".ts": "typescript",
  ".tsx": "typescript",
  ".java": "java",
  ".cpp": "cpp",
  ".cc": "cpp",
  ".go": "go",
};

function detectLanguage(filePath) {
  if (!filePath || typeof filePath !== "string") {
    return "python";
  }
  const dotIdx = filePath.lastIndexOf(".");
  if (dotIdx === -1) {
    return "python";
  }
  const ext = filePath.slice(dotIdx).toLowerCase();
  return EXTENSION_LANGUAGES[ext] || "python";
}

function addFinding(list, ruleId, severity, message, line, suggestion) {
  list.push({
    rule_id: ruleId,
    severity,
    message,
    line,
    suggestion,
  });
}

function analyzePython(lines, findings) {
  const usesLogging = lines.some((ln) => /\blogging\b/.test(ln));
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const lineNo = i + 1;
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) {
      continue;
    }

    if (/^except\s*:/.test(trimmed)) {
      addFinding(
        findings,
        "python.bare-except",
        "warning",
        "Bare `except:` clause catches system-exiting exceptions.",
        lineNo,
        "Replace with `except Exception as exc:`."
      );
      const next = (lines[i + 1] || "").trim();
      if (next === "pass") {
        addFinding(
          findings,
          "python.silent-except",
          "warning",
          "Silent exception handler ignores errors with `pass`.",
          lineNo + 1,
          "Log or handle the exception explicitly."
        );
      }
    }

    if (/^\s*(?:async\s+)?def\s+\w+\s*\([^)]*=\s*(?:\[\]|\{\})/.test(line)) {
      addFinding(
        findings,
        "python.mutable-default",
        "warning",
        "Mutable default argument (`[]` or `{}`) is shared across calls.",
        lineNo,
        "Use `None` as default and initialize inside the function body."
      );
    }

    if (/\b(?:eval|exec)\s*\(/.test(line)) {
      addFinding(
        findings,
        "python.eval-exec",
        "error",
        "Use of `eval()` or `exec()` can execute arbitrary code.",
        lineNo,
        "Replace with safe parsing such as `ast.literal_eval()` or `json.loads()`."
      );
    }

    if (/(?<![=!<>])(?:==|!=)\s*None\b/.test(line)) {
      addFinding(
        findings,
        "python.none-comparison",
        "info",
        "Comparison to `None` should use identity operators.",
        lineNo,
        "Use `is None` or `is not None`."
      );
    }

    if (!usesLogging && /\bprint\s*\(/.test(line)) {
      addFinding(
        findings,
        "python.print-call",
        "info",
        "`print()` call found without `logging` usage.",
        lineNo,
        "Consider using Python's `logging` module for structured output."
      );
    }
  }
}

function analyzeJsTs(lines, language, findings) {
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const lineNo = i + 1;
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("//") || trimmed.startsWith("*")) {
      continue;
    }

    if (/\bvar\s+[A-Za-z_$]/.test(line)) {
      addFinding(
        findings,
        `${language}.var-declaration`,
        "warning",
        "Avoid function-scoped `var` declarations.",
        lineNo,
        "Use `const` or `let` instead."
      );
    }

    const lineWithoutNullEq = line.replace(/(?<![=!<>])(?:==|!=)\s*null\b/g, "");
    if (/(?<![=!<>])(?:==|!=)(?!=)/.test(lineWithoutNullEq)) {
      addFinding(
        findings,
        `${language}.loose-equality`,
        "warning",
        "Loose equality (`==` / `!=`) can cause unexpected type coercion.",
        lineNo,
        "Use strict equality (`===` / `!==`)."
      );
    }

    if (/\beval\s*\(/.test(line)) {
      addFinding(
        findings,
        `${language}.eval-call`,
        "error",
        "Use of `eval()` introduces security risks.",
        lineNo,
        "Remove `eval()` and use safe parsing or explicit dispatch."
      );
    }

    if (/\bconsole\.log\s*\(/.test(line)) {
      addFinding(
        findings,
        `${language}.console-log`,
        "info",
        "Debug `console.log()` call detected.",
        lineNo,
        "Remove debug logs or route through a structured logger."
      );
    }
  }
}

function analyzeMarkers(lines, findings) {
  const markerRe = /\b(SECURITY|FIXME|BUG|HACK|TODO)\b/;
  for (let i = 0; i < lines.length; i += 1) {
    const match = markerRe.exec(lines[i]);
    if (!match) {
      continue;
    }
    const marker = match[1];
    const severity = marker === "SECURITY" || marker === "BUG" ? "warning" : "info";
    addFinding(
      findings,
      `common.marker-${marker.toLowerCase()}`,
      severity,
      `Found unresolved \`${marker}\` marker in source.`,
      i + 1,
      "Resolve or convert into a tracked issue."
    );
  }
}

function analyzeCode(code, language = "python") {
  const normalizedLang = String(language || "python").trim().toLowerCase() || "python";
  const source = typeof code === "string" ? code : "";
  const lines = source.split(/\r?\n/);
  const nonBlankLines = lines.filter((ln) => ln.trim().length > 0).length;
  const findings = [];

  if (normalizedLang === "python") {
    analyzePython(lines, findings);
  } else if (normalizedLang === "javascript" || normalizedLang === "typescript") {
    analyzeJsTs(lines, normalizedLang, findings);
  }
  analyzeMarkers(lines, findings);

  const severityCounts = { error: 0, warning: 0, info: 0 };
  for (const item of findings) {
    severityCounts[item.severity] = (severityCounts[item.severity] || 0) + 1;
  }

  return {
    mode: "offline",
    language: normalizedLang,
    total_lines: lines.length,
    non_blank_lines: nonBlankLines,
    finding_count: findings.length,
    severity_counts: severityCounts,
    findings,
    summary: `Offline analysis (${normalizedLang}): ${findings.length} finding(s) across ${nonBlankLines} non-blank line(s).`,
    analyzed_at: new Date().toISOString(),
  };
}

function formatReportMarkdown(report, filePath = "") {
  const lines = [
    "# DevFabric Offline Analysis Report",
    "",
    `- **File:** ${filePath || "untitled"}`,
    `- **Language:** ${report.language}`,
    `- **Findings:** ${report.finding_count} (${report.severity_counts.error} error, ${report.severity_counts.warning} warning, ${report.severity_counts.info} info)`,
    `- **Analyzed at:** ${report.analyzed_at}`,
    "",
  ];
  if (report.findings.length === 0) {
    lines.push("No issues found by offline checks.");
  } else {
    lines.push("| Line | Severity | Rule | Message | Suggestion |");
    lines.push("| --- | --- | --- | --- | --- |");
    for (const f of report.findings) {
      lines.push(`| ${f.line} | ${f.severity} | \`${f.rule_id}\` | ${f.message} | ${f.suggestion} |`);
    }
  }
  return lines.join("\n") + "\n";
}

module.exports = {
  EXTENSION_LANGUAGES,
  detectLanguage,
  analyzeCode,
  formatReportMarkdown,
};
