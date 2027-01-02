import React, { useState } from 'react';

export default function FindingExplainability({ explanation, defaultExpanded = false }) {
  const [expanded, setExpanded] = useState(defaultExpanded);

  if (!explanation) {
    return null;
  }

  const confidencePct =
    typeof explanation.confidence === 'number'
      ? Math.round(explanation.confidence * 100)
      : null;

  return (
    <div className="finding-explainability">
      <button
        type="button"
        className="explain-toggle-btn"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        {expanded ? 'Hide reasoning' : 'Why was this flagged?'}
      </button>

      {expanded && (
        <div className="explain-details" role="region" aria-label="Finding explanation">
          <div className="explain-badges">
            {explanation.rule_id && (
              <span className="explain-rule-badge">{explanation.rule_id}</span>
            )}
            {explanation.category && (
              <span className="explain-category-badge">{explanation.category}</span>
            )}
            {confidencePct !== null && (
              <span className="explain-confidence-badge">
                Confidence: {confidencePct}%
              </span>
            )}
          </div>

          {explanation.summary && (
            <p className="explain-summary">
              <strong>Summary:</strong> {explanation.summary}
            </p>
          )}
          {explanation.reasoning && (
            <p className="explain-reasoning">
              <strong>Reasoning:</strong> {explanation.reasoning}
            </p>
          )}
          {explanation.impact && (
            <p className="explain-impact">
              <strong>Impact:</strong> {explanation.impact}
            </p>
          )}
          {explanation.evidence && explanation.evidence.snippet && (
            <div className="explain-evidence">
              <strong>Code Evidence:</strong>
              <pre className="explain-snippet">{explanation.evidence.snippet}</pre>
            </div>
          )}
          {explanation.remediation && (
            <p className="explain-remediation">
              <strong>Remediation:</strong> {explanation.remediation}
            </p>
          )}
          {Array.isArray(explanation.references) && explanation.references.length > 0 && (
            <div className="explain-references">
              <strong>References:</strong>
              <ul>
                {explanation.references.map((ref, idx) => (
                  <li key={idx}>
                    <a href={ref} target="_blank" rel="noopener noreferrer">
                      {ref}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
