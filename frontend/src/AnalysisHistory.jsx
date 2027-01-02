import React from 'react';
import './AnalysisHistory.css';

export const HISTORY_KEY = 'devfabric.analysis-history.v1';
export const HISTORY_LIMIT = 20;
const OPERATIONS = { explain: 'Explain Code', 'generate-tests': 'Generate Tests', debug: 'Find Bugs' };

export function readHistory() {
  try {
    const value = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    return Array.isArray(value) ? value.filter(item =>
      item && typeof item.id === 'string' && Object.prototype.hasOwnProperty.call(OPERATIONS, item.operation) &&
      ['python', 'javascript', 'typescript'].includes(item.language) &&
      typeof item.code === 'string' && typeof item.context === 'string' &&
      typeof item.timestamp === 'string' && !Number.isNaN(Date.parse(item.timestamp)) &&
      item.response && typeof item.response === 'object'
    ).slice(0, HISTORY_LIMIT) : [];
  } catch {
    return [];
  }
}

export default function AnalysisHistory({ entries, onOpen, onClear, loading, storageWarning }) {
  const [collapsed, setCollapsed] = React.useState(false);
  return (
    <aside className={`analysis-history ${collapsed ? 'collapsed' : ''}`} aria-label="Recent analyses">
      <button
        type="button"
        className="history-toggle transition-interactive"
        aria-expanded={!collapsed}
        aria-controls="analysis-history-content"
        onClick={() => setCollapsed(!collapsed)}
      >
        {collapsed ? 'Expand history' : 'Recent analyses'}
        <span aria-hidden="true">{collapsed ? ' ▸' : ' ▾'}</span>
      </button>
      <div id="analysis-history-content" hidden={collapsed}>
        <p className="history-note">Saved on this device, including source code and results.</p>
        {storageWarning && <p role="status" className="history-note">{storageWarning}</p>}
        {entries.length === 0 ? <p className="history-note">No recent analyses yet.</p> : (
          <ul className="history-list">
            {entries.map(entry => (
              <li key={entry.id}>
                <button type="button" className="transition-interactive" disabled={loading} onClick={() => onOpen(entry)}>
                  <strong>{OPERATIONS[entry.operation]}</strong>
                  <span>{entry.language}</span>
                  <time dateTime={entry.timestamp}>{new Date(entry.timestamp).toLocaleString()}</time>
                </button>
              </li>
            ))}
          </ul>
        )}
        <button type="button" className="btn-secondary transition-interactive" onClick={onClear} disabled={!entries.length}>
          Clear History
        </button>
      </div>
    </aside>
  );
}
