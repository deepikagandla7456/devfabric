const { RealtimeIdeClient } = require('./realtimeClient');

const SUPPORTED_LANGUAGES = new Set(['python', 'javascript', 'typescript']);

/**
 * Map a DevFabric finding severity string to VS Code DiagnosticSeverity.
 * @param {any} vscode
 * @param {string} severity
 */
function toDiagnosticSeverity(vscode, severity) {
  const normalized = String(severity || 'info').toLowerCase();
  if (normalized === 'error') return vscode.DiagnosticSeverity.Error;
  if (normalized === 'warning') return vscode.DiagnosticSeverity.Warning;
  return vscode.DiagnosticSeverity.Information;
}

/**
 * Activate the DevFabric Real-Time Analysis extension.
 * @param {any} context
 */
function activate(context) {
  // Loaded dynamically so unit tests can exercise RealtimeIdeClient without VS Code host.
  // eslint-disable-next-line global-require, import/no-unresolved
  const vscode = require('vscode');

  const config = vscode.workspace.getConfiguration('devfabric');
  const diagnosticsCollection = vscode.languages.createDiagnosticCollection('devfabric');

  const client = new RealtimeIdeClient({
    url: config.get('serverUrl', 'ws://127.0.0.1:8000/api/ws/ide-analyze'),
    debounceMs: config.get('debounceMs', 50),
    operation: config.get('operation', 'debug'),
    onDiagnostics: (result) => {
      const uri = vscode.Uri.parse(result.uri);
      const items = (result.diagnostics || []).map((finding) => {
        const line = Math.max(0, (Number(finding.line) || 1) - 1);
        const range = new vscode.Range(line, 0, line, 120);
        const message = finding.suggestion
          ? `${finding.message} (${finding.suggestion})`
          : finding.message;
        const diag = new vscode.Diagnostic(
          range,
          message,
          toDiagnosticSeverity(vscode, finding.severity)
        );
        diag.source = 'DevFabric';
        return diag;
      });
      diagnosticsCollection.set(uri, items);
    },
  });

  const analyzeDocument = (document) => {
    if (!document || !SUPPORTED_LANGUAGES.has(document.languageId)) {
      return;
    }
    client.scheduleAnalysis({
      uri: document.uri.toString(),
      code: document.getText(),
      language: document.languageId,
      version: document.version,
    });
  };

  context.subscriptions.push(
    diagnosticsCollection,
    { dispose: () => client.dispose() },
    vscode.workspace.onDidOpenTextDocument(analyzeDocument),
    vscode.workspace.onDidChangeTextDocument((event) => analyzeDocument(event.document)),
    vscode.workspace.onDidCloseTextDocument((document) => {
      const uri = document.uri.toString();
      client.cancel(uri);
      diagnosticsCollection.delete(document.uri);
    })
  );
}

function deactivate() {}

module.exports = { activate, deactivate, toDiagnosticSeverity };
