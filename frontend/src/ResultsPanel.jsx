import React, { useState } from 'react';
import AnalysisVisualizations from './AnalysisVisualizations';
import Collapsible from './Collapsible';

export default function ResultsPanel({ response, resultType, code = '', language = 'python', onError }) {
  const [copied, setCopied] = useState(false);

  const getCopyText = () => {
    if (!response) return '';
    if (resultType === 'explain') {
      return response.analysis || '';
    }
    if (resultType === 'generate-tests') {
      return (response.tests || []).join('\n\n');
    }
    return (response.issues || []).join('\n');
  };

  const handleCopy = async () => {
    const text = getCopyText();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      onError('Could not copy output to clipboard in this browser context.');
    }
  };


  const providerLabel =
    response?.metadata?.provider === 'openai-compatible'
      ? `LLM: ${response.metadata.model || 'OpenAI-compatible'}`
      : 'Local Static Analyzer';

  return (
    <section className="card response" aria-live="polite">
      <div className="card-header">
        <div className="response-title">
          <h2>Result</h2>
          <span className="provider-badge">{providerLabel}</span>
        </div>
        <button type="button" className="btn-secondary" onClick={handleCopy}>
          {copied ? 'Copied!' : 'Copy Output'}
        </button>
      </div>

      {resultType === 'explain' && (
        <>
          <Collapsible text={response.analysis} label="explanation">
            <pre className="output-block">{response.analysis}</pre>
          </Collapsible>
          {Array.isArray(response.suggestions) && response.suggestions.length > 0 && (
            <div className="suggestions">
              <h3>Code Quality Suggestions</h3>
              <ul>
                {response.suggestions.map((suggestion, index) => (
                  <li key={index}>{suggestion}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {resultType === 'generate-tests' && (
        <>
          <p className="result-meta">
            Generated <strong>{response.count}</strong> {response.framework} test block(s)
            for {response.language}.
          </p>
          {(response.tests || []).map((testCode, index) => (
            <Collapsible key={index} text={testCode} label={`test ${index + 1}`}>
              <pre className="output-block">{testCode}</pre>
            </Collapsible>
          ))}
        </>
      )}

      {resultType === 'debug' && (
        <>
          {response.count === 0 ? (
            <div className="alert-success">
              No obvious static bugs or anti-patterns detected.
            </div>
          ) : (
            <div className="issue-list">
              {(response.details || []).map((item, index) => (
                <div className={`issue-item severity-${item.severity}`} key={index}>
                  <div className="issue-meta">
                    <span className="severity-pill">{item.severity.toUpperCase()}</span>
                    {item.line && <span className="line-pill">Line {item.line}</span>}
                  </div>
                  <p className="issue-message">{item.message}</p>
                  {item.suggestion && (
                    <p className="issue-suggestion">Fix: {item.suggestion}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </>
      )}
      <AnalysisVisualizations code={code} language={language} response={response} />
    </section>
  );
}
