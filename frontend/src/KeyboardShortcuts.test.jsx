import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';

let host;
let root;
const originalFetch = global.fetch;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(<App />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete global.IS_REACT_ACT_ENVIRONMENT;
  jest.restoreAllMocks();
  global.fetch = originalFetch;
});

test('opens shortcut help without intercepting typing in the editor', () => {
  const editor = host.querySelector('textarea');
  const dialog = host.querySelector('.shortcut-dialog');
  act(() => editor.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true })));
  expect(dialog.open).toBe(false);
  act(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true })));
  expect(dialog.open).toBe(true);
  act(() => dialog.querySelector('button').click());
  expect(dialog.open).toBe(false);
});

test('runs the selected operation with Control+Enter', async () => {
  const fetchMock = jest.fn().mockResolvedValue({
    ok: true, json: async () => ({ analysis: 'Result', suggestions: [] }),
  });
  global.fetch = fetchMock;
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true }));
  });
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(fetchMock.mock.calls[0][0]).toBe('/api/ai/explain');
  expect(host.textContent).toContain('Result');
});
