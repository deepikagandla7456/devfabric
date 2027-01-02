import { withHealthResponse } from './testUtils/withHealthResponse';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { HISTORY_KEY, readHistory } from './AnalysisHistory';

let host;
let root;
const originalFetch = global.fetch;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.clear();
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(<App />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  localStorage.clear();
  global.fetch = originalFetch;
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

function button(text) {
  return [...host.querySelectorAll('button, label.op-card')].find(el => el.textContent.includes(text));
}

test('saves, reopens and clears analyses across mounts', async () => {
  global.fetch = withHealthResponse(jest.fn().mockResolvedValue({
    ok: true, json: async () => ({ analysis: 'Saved result', suggestions: [] }),
  }));
  const code = host.querySelector('textarea').value;
  await act(async () => button('Run Explain Code').click());
  expect(readHistory()).toHaveLength(1);
  expect(readHistory()[0].code).toBe(code);
  act(() => root.unmount());
  root = createRoot(host);
  act(() => root.render(<App />));
  act(() => button('Explain Code').click());
  expect(host.textContent).toContain('Saved result');
  expect(host.querySelector('textarea').value).toBe(code);
  act(() => button('Clear History').click());
  expect(localStorage.getItem(HISTORY_KEY)).toBe('[]');
  expect(host.textContent).toContain('No recent analyses yet');
});

test('collapses the sidebar and ignores malformed stored entries', () => {
  act(() => button('Recent analyses').click());
  expect(host.querySelector('#analysis-history-content').hidden).toBe(true);
  act(() => button('Expand history').click());
  expect(host.querySelector('#analysis-history-content').hidden).toBe(false);
  localStorage.setItem(HISTORY_KEY, '{invalid');
  expect(readHistory()).toEqual([]);
});
