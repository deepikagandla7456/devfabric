import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import KeyboardShortcuts, {
  ANALYZE_SHORTCUT,
  DEFAULT_SHORTCUTS,
  ShortcutBadge,
  ShortcutTooltip,
} from './KeyboardShortcuts';

let host;
let root;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event('close'));
  };
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete global.IS_REACT_ACT_ENVIRONMENT;
  jest.restoreAllMocks();
});

test('ShortcutBadge renders a semantic kbd element', () => {
  act(() => root.render(<ShortcutBadge>Ctrl+Enter</ShortcutBadge>));
  const badge = host.querySelector('kbd.shortcut-badge');
  expect(badge).not.toBeNull();
  expect(badge.textContent).toBe('Ctrl+Enter');
});

test('ShortcutTooltip renders text, optional shortcut badge, and dismisses on Escape', () => {
  act(() =>
    root.render(
      <ShortcutTooltip id="tip" text="Run analysis" shortcut={ANALYZE_SHORTCUT}>
        <button type="button" aria-describedby="tip">Run</button>
      </ShortcutTooltip>
    )
  );
  const wrapper = host.querySelector('.shortcut-tooltip');
  const tooltip = host.querySelector('[role="tooltip"]');
  expect(tooltip.id).toBe('tip');
  expect(tooltip.textContent).toContain('Run analysis');
  expect(tooltip.textContent).toContain(ANALYZE_SHORTCUT);

  act(() => {
    wrapper.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  });
  expect(wrapper.classList.contains('is-dismissed')).toBe(true);
});

test('opens shortcut help modal via button and closes via header/footer/backdrop', () => {
  act(() => root.render(<KeyboardShortcuts />));
  const trigger = host.querySelector('.shortcut-help-button');
  const dialog = host.querySelector('dialog');
  expect(dialog.open).toBe(false);

  act(() => trigger.click());
  expect(dialog.open).toBe(true);
  for (const item of DEFAULT_SHORTCUTS) {
    expect(dialog.textContent).toContain(item.description);
    expect(dialog.textContent).toContain(item.keys);
  }

  // Close via header X button
  act(() => dialog.querySelector('.shortcut-dialog-close').click());
  expect(dialog.open).toBe(false);

  // Reopen and close via backdrop click
  act(() => trigger.click());
  expect(dialog.open).toBe(true);
  act(() => {
    dialog.dispatchEvent(new MouseEvent('click', { bubbles: true }));
  });
  expect(dialog.open).toBe(false);

  // Reopen and close via footer Close button
  act(() => trigger.click());
  expect(dialog.open).toBe(true);
  act(() => dialog.querySelector('.shortcut-dialog-footer .btn-secondary').click());
  expect(dialog.open).toBe(false);
});

test('opens shortcut help with ? without intercepting typing in form controls', () => {
  act(() =>
    root.render(
      <>
        <textarea aria-label="Editor" />
        <KeyboardShortcuts />
      </>
    )
  );
  const editor = host.querySelector('textarea');
  const dialog = host.querySelector('dialog');

  act(() => {
    editor.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true }));
  });
  expect(dialog.open).toBe(false);

  act(() => {
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true }));
  });
  expect(dialog.open).toBe(true);
});

test('supports custom shortcut definitions', () => {
  const custom = [
    { id: 'save', description: 'Save snippet', keys: 'Ctrl+S', category: 'Files' },
  ];
  act(() => root.render(<KeyboardShortcuts shortcuts={custom} />));
  const dialog = host.querySelector('dialog');
  expect(dialog.textContent).toContain('Files');
  expect(dialog.textContent).toContain('Save snippet');
  expect(dialog.textContent).toContain('Ctrl+S');
});
