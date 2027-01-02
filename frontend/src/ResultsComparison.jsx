import React from 'react';
import './ResultsComparison.css';
import Collapsible from './Collapsible';

const KEYWORDS = new Set([
  'def', 'class', 'return', 'if', 'else', 'elif', 'for', 'while', 'in', 'import',
  'from', 'as', 'try', 'except', 'finally', 'with', 'pass', 'None', 'True', 'False',
  'const', 'let', 'var', 'function', 'export', 'default', 'async', 'await', 'new',
  'throw', 'catch', 'interface', 'type', 'extends', 'true', 'false', 'null',
]);

function highlightLine(line) {
  const pattern = /("[^"\n]*"|'[^'\n]*'|\/\/.*|#.*|\b[A-Za-z_]\w*\b|\b\d+\b)/g;
  const parts = [];
  let end = 0;
  for (const match of line.matchAll(pattern)) {
    if (match.index > end) parts.push(line.slice(end, match.index));
    const token = match[0];
    const kind = /^['"]/.test(token) ? 'string'
      : /^(\/\/|#)/.test(token) ? 'comment'
        : KEYWORDS.has(token) ? 'keyword' : /^\d/.test(token) ? 'number' : '';
    parts.push(kind ? <span key={match.index} className={`compare-token-${kind}`}>{token}</span> : token);
    end = match.index + token.length;
  }
  if (end < line.length) parts.push(line.slice(end));
  return parts;
}

// Bound the LCS table for large snippets. Large inputs still show both complete panels.
export function compareLines(before, after) {
  const left = before.split(/\r?\n/);
  const right = after.split(/\r?\n/);
  const rows = [];
  const cell = (lines, index, kind) => ({ text: lines[index], number: index + 1, kind });
  if (left.length * right.length > 1000000) {
    for (let i = 0; i < Math.max(left.length, right.length); i++) {
      const same = i < left.length && i < right.length && left[i] === right[i];
      rows.push([
        i < left.length ? cell(left, i, same ? 'same' : 'removed') : null,
        i < right.length ? cell(right, i, same ? 'same' : 'added') : null,
      ]);
    }
    return rows;
  }
  const table = Array.from({ length: left.length + 1 }, () => new Uint32Array(right.length + 1));
  for (let i = left.length - 1; i >= 0; i--) {
    for (let j = right.length - 1; j >= 0; j--) {
      table[i][j] = left[i] === right[j]
        ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  let i = 0;
  let j = 0;
  while (i < left.length || j < right.length) {
    if (i < left.length && j < right.length && left[i] === right[j]) {
      rows.push([cell(left, i++, 'same'), cell(right, j++, 'same')]);
      continue;
    }
    const removed = [];
    const added = [];
    while (i < left.length || j < right.length) {
      if (i < left.length && j < right.length && left[i] === right[j]) break;
      if (i < left.length && (j === right.length || table[i + 1][j] >= table[i][j + 1])) {
        removed.push(cell(left, i++, 'removed'));
      } else {
        added.push(cell(right, j++, 'added'));
      }
    }
    for (let k = 0; k < Math.max(removed.length, added.length); k++) {
      rows.push([removed[k] || null, added[k] || null]);
    }
  }
  return rows;
}

export default function ResultsComparison({ before, after }) {
  if (typeof after !== 'string' || !after.trim()) {
    return <p className="compare-note">No revised code was returned for comparison.</p>;
  }
  const rows = compareLines(before, after);
  const changed = rows.some(row => row.some(cell => cell && cell.kind !== 'same'));
  return (
    <section className="compare" aria-labelledby="compare-title">
      <h3 id="compare-title">Code comparison</h3>
      {!changed && <p className="compare-note">No line changes detected.</p>}
      <Collapsible text={before.length > after.length ? before : after} label="comparison">
        <div className="compare-panels">
          {['Before', 'After'].map((label, side) => (
            <div className="compare-panel" key={label}>
              <h4>{label}</h4>
              <pre tabIndex={0} aria-label={`${label} code`}>
                <code>
                  {rows.map((row, index) => {
                    const line = row[side];
                    return (
                      <span className={`compare-line ${line ? line.kind : 'empty'}`} key={index}>
                        <span className="compare-number" aria-hidden="true">{line?.number || ''}</span>
                        <span className="compare-sign" aria-label={line?.kind === 'added' ? 'Added' : line?.kind === 'removed' ? 'Removed' : undefined}>
                          {line?.kind === 'added' ? '+' : line?.kind === 'removed' ? '−' : ' '}
                        </span>
                        <span>{line ? highlightLine(line.text) : ' '}</span>
                      </span>
                    );
                  })}
                </code>
              </pre>
            </div>
          ))}
        </div>
      </Collapsible>
    </section>
  );
}
