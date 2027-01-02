import { withHealthResponse } from './testUtils/withHealthResponse';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';

let host;
let root;
const originalFetch = global.fetch;

beforeEach(() => {
  jest.useFakeTimers();
  global.IS_REACT_ACT_ENVIRONMENT = true;
  global.fetch = withHealthResponse(jest.fn().mockResolvedValue({
    ok: true, json: async () => ({ analysis: 'Result', suggestions: [] }),
  }));
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(<App />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  global.fetch = originalFetch;
  delete global.IS_REACT_ACT_ENVIRONMENT;
  jest.useRealTimers();
});

function typeCode(value) {
  const editor = host.querySelector('textarea');
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
  act(() => {
    setter.call(editor, value);
    editor.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

test('manual mode does not send code while typing', () => {
  typeCode('x = 1');
  act(() => jest.advanceTimersByTime(1000));
  expect(global.fetch).not.toHaveBeenCalled();
});

test('live mode sends only the settled code and cancels pending work on disable', async () => {
  act(() => host.querySelector('input[type=checkbox]').click());
  typeCode('x = 1');
  act(() => jest.advanceTimersByTime(300));
  typeCode('x = 2');
  act(() => jest.advanceTimersByTime(399));
  expect(global.fetch).not.toHaveBeenCalled();
  await act(async () => jest.advanceTimersByTime(1));
  expect(global.fetch).toHaveBeenCalledTimes(1);
  expect(JSON.parse(global.fetch.mock.calls[0][1].body).code).toBe('x = 2');
  typeCode('x = 3');
  act(() => host.querySelector('input[type=checkbox]').click());
  act(() => jest.advanceTimersByTime(400));
  expect(global.fetch).toHaveBeenCalledTimes(1);
});

test('unmount cancels a pending live request', () => {
  act(() => host.querySelector('input[type=checkbox]').click());
  act(() => root.unmount());
  act(() => jest.advanceTimersByTime(400));
  expect(global.fetch).not.toHaveBeenCalled();
});

test('editing aborts an in-flight live request and ignores its stale result', async () => {
  let finishOld;
  global.fetch.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }));
  act(() => host.querySelector('input[type=checkbox]').click());
  act(() => jest.advanceTimersByTime(400));
  const signal = global.fetch.mock.calls[0][1].signal;
  typeCode('new code');
  expect(signal.aborted).toBe(true);
  await act(async () => finishOld({ ok: true, json: async () => ({ analysis: 'Stale' }) }));
  expect(host.textContent).not.toContain('Stale');
  await act(async () => jest.advanceTimersByTime(400));
  expect(host.textContent).toContain('Result');
});
