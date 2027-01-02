import React, { useEffect, useRef, useState } from 'react';
import './KeyboardShortcuts.css';

function detectIsMac() {
  if (typeof navigator === 'undefined') {
    return false;
  }
  const platform =
    navigator.userAgentData?.platform ||
    navigator.platform ||
    navigator.userAgent ||
    '';
  return /Mac|iPhone|iPad|iPod/i.test(platform);
}

export const ANALYZE_SHORTCUT = detectIsMac() ? '⌘+Enter' : 'Ctrl+Enter';

export const DEFAULT_SHORTCUTS = [
  {
    id: 'analyze',
    description: 'Run selected operation',
    keys: ANALYZE_SHORTCUT,
    category: 'Analysis',
  },
  {
    id: 'help',
    description: 'Open keyboard shortcuts help',
    keys: '?',
    category: 'General',
  },
  {
    id: 'close',
    description: 'Close shortcut dialog or dismiss tooltip',
    keys: 'Esc',
    category: 'General',
  },
  {
    id: 'findings-nav',
    description: 'Navigate between debug findings',
    keys: '↑ / ↓',
    category: 'Results',
  },
];

export function ShortcutBadge({ children, className = '' }) {
  const classes = className ? `shortcut-badge ${className}` : 'shortcut-badge';
  return <kbd className={classes}>{children}</kbd>;
}

export function ShortcutTooltip({
  id,
  text,
  shortcut,
  position = 'top',
  children,
}) {
  const [dismissed, setDismissed] = useState(false);

  const handleKeyDown = (event) => {
    if (event.key === 'Escape') {
      setDismissed(true);
    }
  };

  const handleReset = () => {
    if (dismissed) {
      setDismissed(false);
    }
  };

  return (
    <span
      className={`shortcut-tooltip shortcut-tooltip--${position}${dismissed ? ' is-dismissed' : ''}`}
      onKeyDown={handleKeyDown}
      onMouseLeave={handleReset}
      onBlur={handleReset}
    >
      {children}
      <span id={id} role="tooltip" className="shortcut-tooltip-text">
        <span>{text}</span>
        {shortcut && <ShortcutBadge className="shortcut-tooltip-badge">{shortcut}</ShortcutBadge>}
      </span>
    </span>
  );
}

export default function KeyboardShortcuts({ shortcuts = DEFAULT_SHORTCUTS }) {
  const dialogRef = useRef(null);
  const triggerRef = useRef(null);

  const openDialog = () => {
    if (!dialogRef.current || dialogRef.current.open) return;
    dialogRef.current.showModal();
  };

  const closeDialog = () => {
    dialogRef.current?.close();
  };

  const handleDialogClick = (event) => {
    if (event.target === dialogRef.current) {
      closeDialog();
    }
  };

  const handleDialogClose = () => {
    triggerRef.current?.focus();
  };

  useEffect(() => {
    const onKeyDown = (event) => {
      const target = event.target;
      const editing =
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
      if (
        event.key !== '?' ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        editing ||
        event.isComposing ||
        document.querySelector('dialog[open]')
      ) {
        return;
      }
      event.preventDefault();
      openDialog();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const groupedShortcuts = shortcuts.reduce((groups, item) => {
    const group = item.category || 'General';
    if (!groups[group]) groups[group] = [];
    groups[group].push(item);
    return groups;
  }, {});

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="shortcut-help-button"
        onClick={openDialog}
        aria-haspopup="dialog"
        aria-keyshortcuts="Shift+/"
      >
        Keyboard shortcuts <ShortcutBadge>?</ShortcutBadge>
      </button>
      <dialog
        ref={dialogRef}
        className="shortcut-dialog"
        aria-labelledby="shortcut-dialog-title"
        onClick={handleDialogClick}
        onClose={handleDialogClose}
      >
        <div className="shortcut-dialog-panel">
          <div className="shortcut-dialog-header">
            <h2 id="shortcut-dialog-title">Keyboard shortcuts</h2>
            <button
              type="button"
              className="shortcut-dialog-close"
              onClick={closeDialog}
              aria-label="Close keyboard shortcuts"
            >
              ×
            </button>
          </div>
          <div className="shortcut-dialog-body">
            {Object.entries(groupedShortcuts).map(([category, items]) => (
              <section key={category} className="shortcut-group" aria-label={category}>
                <h3 className="shortcut-group-title">{category}</h3>
                <dl>
                  {items.map((item) => (
                    <div key={item.id || item.description}>
                      <dt>{item.description}</dt>
                      <dd>
                        <ShortcutBadge>{item.keys}</ShortcutBadge>
                      </dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
          </div>
          <div className="shortcut-dialog-footer">
            <span className="shortcut-dialog-hint">
              Press <ShortcutBadge>Esc</ShortcutBadge> or click outside to close
            </span>
            <button
              type="button"
              className="btn-secondary"
              onClick={closeDialog}
            >
              Close
            </button>
          </div>
        </div>
      </dialog>
    </>
  );
}
