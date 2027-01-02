"use strict";

const api = window.devfabricDesktop;

const codeInput = document.getElementById("codeInput");
const languageSelect = document.getElementById("languageSelect");
const openBtn = document.getElementById("openBtn");
const analyzeBtn = document.getElementById("analyzeBtn");
const saveBtn = document.getElementById("saveBtn");
const copyBtn = document.getElementById("copyBtn");
const fileLabel = document.getElementById("fileLabel");
const platformInfo = document.getElementById("platformInfo");
const summaryLabel = document.getElementById("summaryLabel");
const resultsContainer = document.getElementById("resultsContainer");

let currentFilePath = "";
let lastReport = null;

function renderReport(report) {
  resultsContainer.innerHTML = "";
  summaryLabel.textContent = `${report.finding_count} finding(s) · ${report.severity_counts.error} err / ${report.severity_counts.warning} warn / ${report.severity_counts.info} info`;

  if (report.findings.length === 0) {
    const p = document.createElement("p");
    p.className = "empty";
    p.textContent = "No issues found by offline checks.";
    resultsContainer.appendChild(p);
    return;
  }

  for (const finding of report.findings) {
    const card = document.createElement("article");
    card.className = `finding ${finding.severity}`;

    const top = document.createElement("div");
    top.className = "finding-top";
    top.textContent = `${finding.severity.toUpperCase()} · ${finding.rule_id} · Line ${finding.line}`;

    const msg = document.createElement("p");
    msg.className = "finding-msg";
    msg.textContent = finding.message;

    const sug = document.createElement("p");
    sug.className = "finding-sug";
    sug.textContent = finding.suggestion;

    card.appendChild(top);
    card.appendChild(msg);
    card.appendChild(sug);
    resultsContainer.appendChild(card);
  }
}

async function handleOpenFile() {
  const result = await api.openFile();
  if (!result) {
    return;
  }
  currentFilePath = result.filePath;
  fileLabel.textContent = result.fileName;
  languageSelect.value = result.language;
  codeInput.value = result.content;
  await handleAnalyze();
}

async function handleAnalyze() {
  const code = codeInput.value;
  if (!code.trim()) {
    summaryLabel.textContent = "Enter or open code first";
    return;
  }
  const report = await api.analyzeOffline(code, languageSelect.value);
  lastReport = report;
  saveBtn.disabled = false;
  copyBtn.disabled = false;
  renderReport(report);
  await api.notify("DevFabric Analysis Complete", report.summary);
}

async function handleSaveReport() {
  if (!lastReport) {
    return;
  }
  const res = await api.saveReport(lastReport, currentFilePath);
  if (res && res.saved) {
    summaryLabel.textContent = `Saved to ${res.path}`;
  }
}

async function handleCopyJson() {
  if (!lastReport) {
    return;
  }
  await api.copyText(JSON.stringify(lastReport, null, 2));
  summaryLabel.textContent = "Copied JSON report to clipboard";
}

openBtn.addEventListener("click", handleOpenFile);
analyzeBtn.addEventListener("click", handleAnalyze);
saveBtn.addEventListener("click", handleSaveReport);
copyBtn.addEventListener("click", handleCopyJson);

api.onMenuAction((action) => {
  if (action === "open-file") handleOpenFile();
  if (action === "analyze") handleAnalyze();
  if (action === "save-report") handleSaveReport();
});

api.getPlatformInfo().then((info) => {
  platformInfo.textContent = `${info.platform} (${info.arch}) · v${info.appVersion}`;
});
