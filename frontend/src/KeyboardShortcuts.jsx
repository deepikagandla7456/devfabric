import React, { useEffect, useRef } from 'react';
import './KeyboardShortcuts.css';

export const ANALYZE_SHORTCUT = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘+Enter' : 'Ctrl+Enter';

export function ShortcutBadge({ children }) {
  return <kbd className="shortcut-badge">{children}</kbd>;
}

export function ShortcutTooltip({ id, text, children }) {
  return (
    <span className="shortcut-tooltip">
      {children}
      <span id={id} role="tooltip" className="shortcut-tooltip-text">{text}</span>
    </span>
  );
}

export default function KeyboardShortcuts() {
  const dialog = useRef(null);

  useEffect(() => {
    const onKeyDown = (event) => {
      const target = event.target;
      const editing = target instanceof HTMLElement &&
        (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
      if (event.key !== '?' || event.ctrlKey || event.metaKey || event.altKey ||
        editing || event.isComposing || document.querySelector('dialog[open]')) return;
      event.preventDefault();
      dialog.current?.showModal();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  return (
    <>
      <button type="button" className="shortcut-help-button transition-interactive" onClick={() => dialog.current?.showModal()}>
        Keyboard shortcuts <ShortcutBadge>?</ShortcutBadge>
      </button>
      <dialog ref={dialog} className="shortcut-dialog" aria-labelledby="shortcut-dialog-title">
        <h2 id="shortcut-dialog-title">Keyboard shortcuts</h2>
        <dl>
          <div><dt>Run selected operation</dt><dd><ShortcutBadge>{ANALYZE_SHORTCUT}</ShortcutBadge></dd></div>
          <div><dt>Open shortcut help</dt><dd><ShortcutBadge>?</ShortcutBadge></dd></div>
          <div><dt>Close this dialog</dt><dd><ShortcutBadge>Esc</ShortcutBadge></dd></div>
        </dl>
        <button type="button" className="btn-secondary transition-interactive" onClick={() => dialog.current?.close()}>Close</button>
      </dialog>
    </>
  );
}
