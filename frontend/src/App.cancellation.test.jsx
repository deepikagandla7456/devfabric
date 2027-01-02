import { withHealthResponse } from './testUtils/withHealthResponse';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

let host;
let root;
const originalFetch = global.fetch;

function findButton(pattern) {
  return Array.from(host.querySelectorAll('button, label.op-card')).find((btn) =>
    pattern.test(btn.getAttribute('aria-label') || btn.textContent || '')
  );
}

describe('DevFabric request cancellation', () => {
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    global.fetch = withHealthResponse(jest.fn());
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
  });

  test('cancels an in-flight analysis when Cancel is clicked and resets loading and errors', async () => {
    const firstRequest = createDeferred();
    let capturedSignal;

    global.fetch.mockImplementationOnce((_url, options) => {
      capturedSignal = options.signal;
      return firstRequest.promise;
    });

    act(() => findButton(/run explain code/i).click());

    expect(host.querySelector('[role="status"]').textContent).toContain('Analyzing...');
    const cancelButton = findButton(/cancel/i);
    expect(cancelButton).toBeTruthy();
    expect(capturedSignal.aborted).toBe(false);

    act(() => cancelButton.click());

    expect(capturedSignal.aborted).toBe(true);
    expect(host.querySelector('[role="status"]')).toBeNull();
    expect(findButton(/cancel/i)).toBeUndefined();
    expect(host.querySelector('[role="alert"]')).toBeNull();

    const abortError = new Error('The user aborted a request.');
    abortError.name = 'AbortError';

    await act(async () => {
      firstRequest.reject(abortError);
      await Promise.resolve();
    });

    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(host.querySelector('[role="status"]')).toBeNull();
  });

  test('cancels in-flight request when a replacement analysis is started and only applies the latest response', async () => {
    const firstRequest = createDeferred();
    const secondRequest = createDeferred();
    const signals = [];

    global.fetch
      .mockImplementationOnce((_url, options) => {
        signals.push(options.signal);
        return firstRequest.promise;
      })
      .mockImplementationOnce((_url, options) => {
        signals.push(options.signal);
        return secondRequest.promise;
      });

    act(() => findButton(/run explain code/i).click());
    expect(host.querySelector('[role="status"]').textContent).toContain('Analyzing...');
    expect(signals[0].aborted).toBe(false);

    act(() => findButton(/find bugs/i).click());
    act(() => findButton(/run find bugs/i).click());

    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);
    expect(host.querySelector('[role="status"]').textContent).toContain('Analyzing...');

    await act(async () => {
      firstRequest.resolve({
        ok: true,
        status: 200,
        json: async () => ({ analysis: 'Stale explanation result' }),
      });
      await Promise.resolve();
    });

    expect(host.textContent).not.toContain('Stale explanation result');
    expect(host.querySelector('[role="status"]').textContent).toContain('Analyzing...');

    await act(async () => {
      secondRequest.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          count: 1,
          details: [
            {
              severity: 'high',
              line: 6,
              message: 'Avoid eval() on untrusted input.',
              suggestion: 'Use ast.literal_eval instead.',
            },
          ],
        }),
      });
      await Promise.resolve();
    });

    expect(host.querySelector('[role="status"]')).toBeNull();
    expect(host.textContent).toContain('Avoid eval() on untrusted input.');
    expect(host.textContent).not.toContain('Stale explanation result');
    expect(host.querySelector('[role="alert"]')).toBeNull();
  });

  test('cancels in-flight request when language changes', async () => {
    const firstRequest = createDeferred();
    let capturedSignal;

    global.fetch.mockImplementationOnce((_url, options) => {
      capturedSignal = options.signal;
      return firstRequest.promise;
    });

    act(() => findButton(/run explain code/i).click());
    expect(host.querySelector('[role="status"]').textContent).toContain('Analyzing...');

    const select = host.querySelector('select[aria-label="Programming language"]');
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
    act(() => {
      setter.call(select, 'javascript');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });

    expect(capturedSignal.aborted).toBe(true);
    expect(host.querySelector('[role="status"]')).toBeNull();
    expect(host.querySelector('[role="alert"]')).toBeNull();
  });
});
