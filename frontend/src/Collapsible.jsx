import React, { useId, useState } from 'react';
import './Collapsible.css';

// Estimated rows, so that long wrapped lines count too.
export function isLongCode(text = '') {
  const rows = text.split('\n').reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 80)), 0);
  return rows > 20;
}

export default function Collapsible({ text, label, children }) {
  const [expanded, setExpanded] = useState(false);
  const id = useId();

  if (!isLongCode(text)) return children;

  return (
    <div className="collapsible">
      <button
        type="button"
        className="btn-secondary collapsible-toggle"
        aria-expanded={expanded}
        aria-controls={id}
        onClick={() => setExpanded((value) => !value)}
      >
        {expanded ? 'Collapse' : 'Expand'} {label}
      </button>
      <div id={id} className={expanded ? undefined : 'is-collapsed'}>
        {children}
      </div>
    </div>
  );
}
