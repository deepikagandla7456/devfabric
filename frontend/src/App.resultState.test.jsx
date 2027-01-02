import { withHealthResponse } from './testUtils/withHealthResponse';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import {
  createResultSnapshot,
  formatChangedFields,
  getChangedRequestFields,
} from './resultState';

global.IS_REACT_ACT_ENVIRONMENT = true;

function setNativeValue(element, value) {
  const prototype =
    element instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : element instanceof HTMLSelectElement
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(prototype, 'value');
  descriptor.set.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
  element.dispatchEvent(new Event('change', { bubbles: true }));
}

function getButtonByText(container, text) {
  return Array.from(container.querySelectorAll('button, label.op-card')).find((button) =>
    button.textContent.includes(text)
  );
}

function mockJsonResponse(body, ok = true, status = 200) {
  return Promise.resolve({
    ok,
    status,
    json: () => Promise.resolve(body),
  });
}

describe('resultState helpers', () => {
  test('createResultSnapshot preserves request metadata and clears context for generate-tests', () => {
    const snapshot = createResultSnapshot({
      operation: 'generate-tests',
      operationLabel: 'Generate Tests',
      language: 'python',
      code: 'def add(a, b): return a + b',
      context: 'ignored context',
      data: { count: 1, tests: ['def test_add(): assert True'] },
    });

    expect(snapshot.operation).toBe('generate-tests');
    expect(snapshot.operationLabel).toBe('Generate Tests');
    expect(snapshot.languageLabel).toBe('Python');
    expect(snapshot.context).toBe('');
  });

  test('getChangedRequestFields detects operation, language, source, and context changes', () => {
    const snapshot = createResultSnapshot({
      operation: 'explain',
      operationLabel: 'Explain Code',
      language: 'python',
      code: 'x = 1',
      context: 'review',
      data: {},
    });

    expect(
      getChangedRequestFields(snapshot, {
        operation: 'explain',
        language: 'python',
        code: 'x = 1',
        context: 'review',
      })
    ).toEqual([]);

    expect(
      getChangedRequestFields(snapshot, {
        operation: 'debug',
        language: 'javascript',
        code: 'const x = 1;',
        context: 'refactor',
      })
    ).toEqual(['operation', 'language', 'source code', 'context']);
  });

  test('getChangedRequestFields ignores context changes for generate-tests snapshots', () => {
    const snapshot = createResultSnapshot({
      operation: 'generate-tests',
      operationLabel: 'Generate Tests',
      language: 'python',
      code: 'x = 1',
      context: 'initial',
      data: {},
    });

    expect(
      getChangedRequestFields(snapshot, {
        operation: 'generate-tests',
        language: 'python',
        code: 'x = 1',
        context: 'updated context',
      })
    ).toEqual([]);
  });

  test('formatChangedFields formats lists cleanly', () => {
    expect(formatChangedFields([])).toBe('');
    expect(formatChangedFields(['operation'])).toBe('operation');
    expect(formatChangedFields(['operation', 'language'])).toBe('operation and language');
    expect(formatChangedFields(['operation', 'language', 'source code'])).toBe(
      'operation, language, and source code'
    );
  });
});

describe('App dashboard result state handling', () => {
  let container;
  let root;
  let originalFetch;
  let originalClipboard;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    originalFetch = global.fetch;
    originalClipboard = navigator.clipboard;
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: jest.fn(() => Promise.resolve()),
      },
    });
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
    global.fetch = originalFetch;
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: originalClipboard,
    });
    jest.restoreAllMocks();
  });

  async function renderApp() {
    await act(async () => {
      root.render(<App />);
    });
  }

  async function runExplain() {
    global.fetch = withHealthResponse(jest.fn(() =>
      mockJsonResponse({
        analysis: 'Explain output for Python snippet',
        suggestions: ['Add type hints'],
        metadata: { provider: 'local-analyzer' },
      })
    ));

    await act(async () => {
      getButtonByText(container, 'Run Explain Code').click();
    });
  }

  test('retains previous result under its original operation when switching operations and clears notice when switching back', async () => {
    await renderApp();
    await runExplain();

    const resultSection = container.querySelector('[data-result-operation]');
    expect(resultSection.getAttribute('data-result-operation')).toBe('explain');
    expect(container.querySelector('.origin-badge').textContent).toContain('Explain Code');
    expect(container.querySelector('.origin-badge').textContent).toContain('Python');
    expect(container.querySelector('.alert-outdated')).toBeNull();

    // Switch to Find Bugs without re-running.
    await act(async () => {
      getButtonByText(container, 'Find Bugs').click();
    });

    expect(container.querySelector('[data-result-operation]').getAttribute('data-result-operation')).toBe('explain');
    expect(container.textContent).toContain('Explain output for Python snippet');
    expect(container.querySelector('.stale-badge').textContent).toBe('Outdated');
    expect(container.querySelector('.alert-outdated').textContent).toContain('operation');
    expect(container.querySelector('.alert-outdated').textContent).toContain('Run Find Bugs to update');

    // Copying still copies the displayed Explain result, not the newly selected operation.
    await act(async () => {
      getButtonByText(container, 'Copy Output').click();
    });
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('Explain output for Python snippet');

    // Switching back to Explain Code removes the outdated warning.
    await act(async () => {
      getButtonByText(container, 'Explain Code').click();
    });
    expect(container.querySelector('.alert-outdated')).toBeNull();
    expect(container.querySelector('.stale-badge')).toBeNull();
  });

  test('retains previous result and marks it outdated when language or source code changes', async () => {
    await renderApp();
    await runExplain();

    const select = container.querySelector('select[aria-label="Programming language"]');
    await act(async () => {
      setNativeValue(select, 'javascript');
    });

    expect(container.querySelector('.origin-badge').textContent).toContain('Python');
    expect(container.querySelector('.alert-outdated').textContent).toContain('language');

    const textarea = container.querySelector('textarea[aria-label="Code to analyze"]');
    await act(async () => {
      setNativeValue(textarea, 'const value = 42;');
    });

    expect(container.querySelector('.alert-outdated').textContent).toContain('language and source code');

    await act(async () => {
      getButtonByText(container, 'Clear Result').click();
    });
    expect(container.querySelector('[data-result-operation]')).toBeNull();
  });

  test('marks result outdated when Load Sample changes the code', async () => {
    await renderApp();
    await runExplain();

    const select = container.querySelector('select[aria-label="Programming language"]');
    await act(async () => {
      setNativeValue(select, 'typescript');
    });
    await act(async () => {
      getButtonByText(container, 'Load Sample').click();
    });

    const notice = container.querySelector('.alert-outdated').textContent;
    expect(notice).toContain('language');
    expect(notice).toContain('source code');
    expect(container.textContent).toContain('Explain output for Python snippet');
  });

  test('replaces outdated result when running the new operation and clears old result on error', async () => {
    await renderApp();
    await runExplain();

    await act(async () => {
      getButtonByText(container, 'Find Bugs').click();
    });

    global.fetch = withHealthResponse(jest.fn(() =>
      mockJsonResponse({
        count: 1,
        issues: ['[WARNING] (Line 1) Mutable default argument'],
        details: [
          {
            severity: 'warning',
            line: 1,
            message: 'Mutable default argument',
            suggestion: 'Default to None',
          },
        ],
        metadata: { provider: 'local-analyzer' },
      })
    ));

    await act(async () => {
      getButtonByText(container, 'Run Find Bugs').click();
    });

    expect(container.querySelector('[data-result-operation]').getAttribute('data-result-operation')).toBe('debug');
    expect(container.querySelector('.origin-badge').textContent).toContain('Find Bugs');
    expect(container.querySelector('.alert-outdated')).toBeNull();
    expect(container.textContent).toContain('Mutable default argument');

    // A failed subsequent run clears the previous result instead of mixing it with the error.
    // Use a changed snippet so this run exercises the API rather than the successful response cache.
    await act(async () => {
      setNativeValue(container.querySelector('textarea'), 'def changed(): pass');
    });
    global.fetch = withHealthResponse(jest.fn(() => mockJsonResponse({ detail: 'Backend unavailable' }, false, 500)));

    await act(async () => {
      getButtonByText(container, 'Run Find Bugs').click();
    });

    expect(container.querySelector('[data-result-operation]')).toBeNull();
    expect(container.querySelector('[role="alert"]').textContent).toContain('Backend unavailable');
  });

  test('tracks context changes for explain results but not for generate-tests results', async () => {
    await renderApp();
    await runExplain();

    const contextInput = container.querySelector('#context-input');
    await act(async () => {
      setNativeValue(contextInput, 'performance review');
    });

    expect(container.querySelector('.alert-outdated').textContent).toContain('context');

    await act(async () => {
      getButtonByText(container, 'Generate Tests').click();
    });

    global.fetch = withHealthResponse(jest.fn(() =>
      mockJsonResponse({
        count: 1,
        language: 'python',
        framework: 'pytest',
        tests: ['def test_fetch_user_scores(): assert True'],
        metadata: { provider: 'local-analyzer' },
      })
    ));

    await act(async () => {
      getButtonByText(container, 'Run Generate Tests').click();
    });

    expect(container.querySelector('.origin-badge').textContent).toContain('Generate Tests');
    expect(container.querySelector('.alert-outdated')).toBeNull();
  });
});
