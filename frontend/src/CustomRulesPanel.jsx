import React, { useState } from 'react';
import './CustomRulesPanel.css';

const DEFAULT_RULES_CONFIG = JSON.stringify(
  {
    version: 1,
    rules: [
      {
        id: 'team.no-pickle',
        severity: 'error',
        languages: ['python'],
        message: 'Avoid importing {match}; use JSON instead.',
        suggestion: 'Replace pickle with json for untrusted input.',
        match: { import: 'pickle' },
      },
    ],
  },
  null,
  2
);

function formatRuleErrors(detail) {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const prefix = item.path ? `${item.path}: ` : '';
        return `${prefix}${item.msg || 'Invalid rule definition'}`;
      })
      .join(' | ');
  }
  return 'Custom rule evaluation failed.';
}

function CustomRulesPanel({ code, language, apiKey = '' }) {
  const [rulesText, setRulesText] = useState(DEFAULT_RULES_CONFIG);
  const [includeBuiltin, setIncludeBuiltin] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleLoadFile = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const content = await file.text();
      setRulesText(content);
      setError('');
      setResult(null);
    } catch {
      setError('Could not read the selected rules file.');
    } finally {
      event.target.value = '';
    }
  };

  const handleRunRules = async () => {
    if (!code || !code.trim()) {
      setError('Please enter source code before running custom rules.');
      return;
    }

    let parsedRules;
    try {
      parsedRules = JSON.parse(rulesText);
    } catch (err) {
      setError(`Invalid rules JSON: ${err.message}`);
      return;
    }

    setLoading(true);
    setError('');
    setResult(null);

    try {
      const headers = { 'Content-Type': 'application/json' };
      if (apiKey) {
        headers['X-API-Key'] = apiKey;
      }

      const res = await fetch('/api/ai/custom-rules', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          code,
          language,
          rules: parsedRules,
          include_builtin: includeBuiltin,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(formatRuleErrors(data.detail));
      }
      setResult(data);
    } catch (err) {
      setError(err.message || 'Unable to reach /api/ai/custom-rules.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="card custom-rules-panel" aria-labelledby="custom-rules-heading">
      <div className="card-header">
        <h2 id="custom-rules-heading">Custom Rules Configuration</h2>
        <div className="controls">
          <label className="btn-secondary custom-rules-upload">
            Load JSON
            <input
              type="file"
              accept=".json,application/json"
              onChange={handleLoadFile}
              hidden
            />
          </label>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setRulesText(DEFAULT_RULES_CONFIG);
              setError('');
              setResult(null);
            }}
          >
            Reset Example
          </button>
        </div>
      </div>

      <label htmlFor="custom-rules-json" className="custom-rules-label">
        Rule configuration JSON (format v1)
      </label>
      <textarea
        id="custom-rules-json"
        value={rulesText}
        onChange={(e) => setRulesText(e.target.value)}
        rows={10}
        spellCheck={false}
      />

      <div className="custom-rules-actions">
        <label className="custom-rules-checkbox">
          <input
            type="checkbox"
            checked={includeBuiltin}
            onChange={(e) => setIncludeBuiltin(e.target.checked)}
          />
          Include built-in rules
        </label>
        <button
          type="button"
          className="btn-primary"
          onClick={handleRunRules}
          disabled={loading}
        >
          {loading ? 'Checking rules...' : 'Run Custom Rules'}
        </button>
      </div>

      {error && (
        <div className="alert-error" role="alert">
          <strong>Error:</strong> {error}
        </div>
      )}

      {result && (
        <div className="custom-rules-results" aria-live="polite">
          <p className="result-meta">
            Checked <strong>{result.rules_checked}</strong> rule(s) — found{' '}
            <strong>{result.count}</strong> finding(s).
          </p>
          {result.count === 0 ? (
            <div className="alert-success">No custom rule violations found.</div>
          ) : (
            <div className="issue-list">
              {result.findings.map((finding, index) => (
                <div className={`issue-item severity-${finding.severity}`} key={`${finding.rule_id}-${index}`}>
                  <div className="issue-meta">
                    <span className="severity-pill">{finding.severity.toUpperCase()}</span>
                    <span className="line-pill">{finding.rule_id}</span>
                    {finding.line !== null && finding.line !== undefined && (
                      <span className="line-pill">Line {finding.line}</span>
                    )}
                  </div>
                  <p className="issue-message">{finding.message}</p>
                  {finding.suggestion && (
                    <p className="issue-suggestion">Fix: {finding.suggestion}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default CustomRulesPanel;
