import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import '@testing-library/jest-dom';
import App from './App';
import {
  createResultSnapshot,
  formatChangedFields,
  getChangedRequestFields,
} from './resultState';

describe('DevFabric App', () => {
  beforeEach(() => {
    global.fetch = jest.fn();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('switches operations and toggles optional context input', () => {
    render(<App />);

    const explainBtn = screen.getByRole('button', { name: /^Explain Code/i });
    const generateTestsBtn = screen.getByRole('button', { name: /^Generate Tests/i });
    const findBugsBtn = screen.getByRole('button', { name: /^Find Bugs/i });

    expect(explainBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(/Optional context/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Explain Code/i })).toBeInTheDocument();

    fireEvent.click(generateTestsBtn);
    expect(generateTestsBtn).toHaveAttribute('aria-pressed', 'true');
    expect(explainBtn).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByLabelText(/Optional context/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Generate Tests/i })).toBeInTheDocument();

    fireEvent.click(findBugsBtn);
    expect(findBugsBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(/Optional context/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Find Bugs/i })).toBeInTheDocument();
  });

  test('populates AI model dropdown from live models endpoint', async () => {
    global.fetch = jest.fn((url) => {
      if (String(url).includes('/api/ai/models')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            models: ['gpt-4o-mini', 'custom-model'],
            default_model: 'gpt-4o-mini',
            llm_configured: true,
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ auth_required: false }),
      });
    });

    render(<App />);

    const modelSelect = await screen.findByLabelText(/AI model/i);
    expect(modelSelect).not.toBeDisabled();
    expect(modelSelect).toHaveValue('gpt-4o-mini');
    expect(screen.getByRole('option', { name: /custom-model/i })).toBeInTheDocument();

    fireEvent.change(modelSelect, { target: { value: 'custom-model' } });
    expect(modelSelect).toHaveValue('custom-model');

    fireEvent.click(screen.getByLabelText(/Force local analysis/i));
    expect(modelSelect).toBeDisabled();
  });

  test('switches languages and loads corresponding sample snippets', () => {
    render(<App />);

    const languageSelect = screen.getByLabelText(/Programming language/i);
    const codeInput = screen.getByLabelText(/Code to analyze/i);
    const loadSampleBtn = screen.getByRole('button', { name: /Load Sample/i });

    expect(languageSelect).toHaveValue('python');
    expect(codeInput.value).toContain('def fetch_user_scores');

    fireEvent.change(codeInput, { target: { value: '' } });
    expect(codeInput).toHaveValue('');

    fireEvent.change(languageSelect, { target: { value: 'javascript' } });
    fireEvent.click(loadSampleBtn);
    expect(codeInput.value).toContain('function filterActiveUsers');

    fireEvent.change(languageSelect, { target: { value: 'typescript' } });
    fireEvent.click(loadSampleBtn);
    expect(codeInput.value).toContain('export function getPendingTasks');
  });

  test('shows validation error and skips fetch when code input is empty', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
    fireEvent.change(codeInput, { target: { value: '   ' } });

    fireEvent.click(screen.getByRole('button', { name: /Run Explain Code/i }));

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Please paste or load a code snippet before running DevFabric.'
    );
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('renders explain API success response with analysis and suggestions', async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        analysis: 'Detected 1 function: add(a, b).',
        suggestions: ['Add type annotations', 'Add a docstring'],
        metadata: { provider: 'local-analyzer' },
      }),
    });

    render(<App />);

    const contextInput = screen.getByLabelText(/Optional context/i);
    fireEvent.change(contextInput, { target: { value: 'math helper' } });
    fireEvent.click(screen.getByRole('button', { name: /Run Explain Code/i }));

    await waitFor(() => {
      expect(screen.getByText('Detected 1 function: add(a, b).')).toBeInTheDocument();
    });

    expect(global.fetch).toHaveBeenCalledWith('/api/ai/explain', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: screen.getByLabelText(/Code to analyze/i).value,
        query: 'explain',
        context: 'math helper',
        language: 'python',
      }),
    });

    expect(screen.getByText('Local Static Analyzer')).toBeInTheDocument();
    expect(screen.getByText('Code Quality Suggestions')).toBeInTheDocument();
    expect(screen.getByText('Add type annotations')).toBeInTheDocument();
    expect(screen.getByText('Add a docstring')).toBeInTheDocument();
  });

  test('renders generate-tests API success response for JavaScript', async () => {
    global.fetch.mockImplementation((url) => {
      if (String(url).includes('/api/ai/models')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ models: [], default_model: '', llm_configured: false }),
        });
      }
      if (String(url).includes('/api/health')) {
        return Promise.resolve({ ok: true, json: async () => ({ auth_required: false }) });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          framework: 'jest',
          language: 'javascript',
          count: 1,
          tests: ["test('filterActiveUsers works', () => {\n  expect(true).toBe(true);\n});"],
          metadata: { provider: 'openai-compatible', model: 'gpt-4o-mini' },
        }),
      });
    });

    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: /^Generate Tests/i }));
    fireEvent.change(screen.getByLabelText(/Programming language/i), {
      target: { value: 'javascript' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Generate Tests/i }));

    expect(await screen.findByText(/filterActiveUsers works/)).toBeInTheDocument();
  });
});

describe('Editor character and line count indicator', () => {
  test('displays live line and character counts and warns near or over limit', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
    const initialLines = codeInput.value.split(/\r?\n/).length;
    const initialChars = codeInput.value.length;

    expect(
      screen.getByText(`${initialLines} lines · ${initialChars} / 50,000 characters`)
    ).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: '' } });
    expect(screen.getByText('0 lines · 0 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'print("hi")' } });
    expect(screen.getByText('1 line · 11 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(45000) } });
    expect(screen.getByText('1 line · 45,000 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Approaching 50,000 character limit');

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(50001) } });
    expect(screen.getByText('1 line · 50,001 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Exceeds 50,000 character limit');
    expect(codeInput).toHaveClass('input-error');
  });
});

test('skip link targets and focuses the main content', () => {
  const previous = globalThis.IS_REACT_ACT_ENVIRONMENT;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    act(() => root.render(<App />));
    const link = container.querySelector('a');
    const main = container.querySelector('main');
    expect(link.textContent).toBe('Skip to main content');
    expect(link.getAttribute('href')).toBe('#main-content');
    expect(main.id).toBe('main-content');
    expect(main.tabIndex).toBe(-1);
    act(() => link.click());
    expect(document.activeElement).toBe(main);
  } finally {
    act(() => root.unmount());
    container.remove();
    globalThis.IS_REACT_ACT_ENVIRONMENT = previous;
  }
});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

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
  return Array.from(container.querySelectorAll('button')).find((button) =>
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
    global.fetch = jest.fn(() =>
      mockJsonResponse({
        analysis: 'Explain output for Python snippet',
        suggestions: ['Add type hints'],
        metadata: { provider: 'local-analyzer' },
      })
    );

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

    global.fetch = jest.fn(() =>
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
    );

    await act(async () => {
      getButtonByText(container, 'Run Find Bugs').click();
    });

    expect(container.querySelector('[data-result-operation]').getAttribute('data-result-operation')).toBe('debug');
    expect(container.querySelector('.origin-badge').textContent).toContain('Find Bugs');
    expect(container.querySelector('.alert-outdated')).toBeNull();
    expect(container.textContent).toContain('Mutable default argument');

    // A failed subsequent run clears the previous result instead of mixing it with the error.
    global.fetch = jest.fn(() => mockJsonResponse({ detail: 'Backend unavailable' }, false, 500));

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

    global.fetch = jest.fn(() =>
      mockJsonResponse({
        count: 1,
        language: 'python',
        framework: 'pytest',
        tests: ['def test_fetch_user_scores(): assert True'],
        metadata: { provider: 'local-analyzer' },
      })
    );

    await act(async () => {
      getButtonByText(container, 'Run Generate Tests').click();
    });

    expect(container.querySelector('.origin-badge').textContent).toContain('Generate Tests');
    expect(container.querySelector('.alert-outdated')).toBeNull();
  });
});

describe('App debug line highlighting', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    global.fetch = jest.fn();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  const runDebugAnalysis = async (codeText, details) => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        issues: details.map((d) => d.message),
        details,
        count: details.length,
        metadata: { provider: 'local-analyzer' },
      }),
    });

    render(<App />);

    fireEvent.click(screen.getByRole('button', { name: /^Find Bugs/i }));
    fireEvent.change(screen.getByLabelText(/Code to analyze/i), {
      target: { value: codeText },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Find Bugs/i }));

    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'Submitted source code' })).toBeInTheDocument();
    });
  };

  test('renders generate-tests API success response for JavaScript', async () => {
    global.fetch.mockImplementation((url) => {
      if (String(url).includes('/api/ai/models')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ models: [], default_model: '', llm_configured: false }),
        });
      }
      if (String(url).includes('/api/health')) {
        return Promise.resolve({ ok: true, json: async () => ({ auth_required: false }) });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          framework: 'jest',
          language: 'javascript',
          count: 1,
          tests: ["test('filterActiveUsers works', () => {\n  expect(true).toBe(true);\n});"],
          metadata: { provider: 'openai-compatible', model: 'gpt-4o-mini' },
        }),
      });
    });

    render(<App />);

    fireEvent.click(screen.getByRole('button', { name: /^Generate Tests/i }));
    fireEvent.change(screen.getByLabelText(/Programming language/i), {
      target: { value: 'javascript' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Run Generate Tests/i }));

    await waitFor(() => {
      expect(screen.getByText(/test block\(s\) for javascript\./i)).toBeInTheDocument();
    });

    expect(screen.getByText(/filterActiveUsers works/)).toBeInTheDocument();
  });

  test('renders debug API success response for detected issues and clean code', async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          count: 1,
          issues: ['Line 3: Avoid unsafe eval()'],
          details: [
            {
              severity: 'error',
              line: 3,
              message: 'Avoid unsafe eval()',
              suggestion: 'Use ast.literal_eval() instead.',
            },
          ],
          metadata: { provider: 'local-analyzer' },
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          count: 0,
          issues: [],
          details: [],
          metadata: { provider: 'local-analyzer' },
        }),
      });

    render(<App />);

    fireEvent.click(screen.getByRole('button', { name: /^Find Bugs/i }));
    fireEvent.click(screen.getByRole('button', { name: /Run Find Bugs/i }));

    await waitFor(() => {
      expect(screen.getByText('Avoid unsafe eval()')).toBeInTheDocument();
    });

    expect(screen.getByText('ERROR')).toBeInTheDocument();
    expect(screen.getByText('Line 3')).toBeInTheDocument();
    expect(screen.getByText('Fix: Use ast.literal_eval() instead.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Run Find Bugs/i }));

    await waitFor(() => {
      expect(
        screen.getByText('No obvious static bugs or anti-patterns detected.')
      ).toBeInTheDocument();
    });
  });

  test('renders error alert when fetch fails with network error', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Failed to fetch'));

    render(<App />);

    fireEvent.click(screen.getByRole('button', { name: /Run Explain Code/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Failed to fetch');
    });
  });

  test('renders API detail errors for non-OK responses', async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: false,
        status: 400,
        json: async () => ({ detail: 'Code snippet cannot be empty' }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 422,
        json: async () => ({ detail: [{ msg: 'String should have at least 1 character' }] }),
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
        json: async () => {
          throw new Error('Invalid JSON');
        },
      });

    render(<App />);

    const runButton = screen.getByRole('button', { name: /Run Explain Code/i });

    fireEvent.click(runButton);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Code snippet cannot be empty');
    });

    fireEvent.click(runButton);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'String should have at least 1 character'
      );
    });

    fireEvent.click(runButton);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Request failed with status 500');
    });
  });

  test('highlights matching 1-based line on pointer click and deselects on second click', async () => {
    const scrollIntoViewMock = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoViewMock;

    await runDebugAnalysis('line one\nline two\nline three', [
      {
        severity: 'warning',
        message: 'Avoid bare except',
        line: 2,
        suggestion: 'Catch specific exceptions',
      },
    ]);

    const findingButton = screen.getByRole('button', { name: /Avoid bare except/i });
    fireEvent.click(findingButton);

    expect(findingButton).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('Highlighting Line 2')).toBeInTheDocument();

    const sourceRegion = screen.getByRole('region', { name: 'Submitted source code' });
    const highlightedRows = sourceRegion.querySelectorAll('[data-highlighted="true"]');
    expect(highlightedRows).toHaveLength(1);
    expect(highlightedRows[0]).toHaveAttribute('data-line-number', '2');
    expect(highlightedRows[0]).toHaveAttribute('aria-current', 'true');
    expect(within(highlightedRows[0]).getByText('line two')).toBeInTheDocument();
    expect(scrollIntoViewMock).toHaveBeenCalled();

    fireEvent.click(findingButton);
    expect(findingButton).toHaveAttribute('aria-pressed', 'false');
    expect(sourceRegion.querySelectorAll('[data-highlighted="true"]')).toHaveLength(0);
  });

  test('supports keyboard ArrowDown/ArrowUp navigation between findings', async () => {
    await runDebugAnalysis('alpha\nbeta\ngamma', [
      { severity: 'error', message: 'First issue', line: 1, suggestion: '' },
      { severity: 'info', message: 'Second issue', line: 3, suggestion: '' },
    ]);

    const firstButton = screen.getByRole('button', { name: /First issue/i });
    const secondButton = screen.getByRole('button', { name: /Second issue/i });

    firstButton.focus();
    expect(firstButton).toHaveFocus();

    fireEvent.keyDown(firstButton, { key: 'ArrowDown' });
    expect(secondButton).toHaveFocus();

    fireEvent.keyDown(secondButton, { key: 'ArrowUp' });
    expect(firstButton).toHaveFocus();
  });

  test('handles missing and out-of-range line values safely without altering reported line numbers', async () => {
    await runDebugAnalysis('only one line\nsecond line', [
      { severity: 'warning', message: 'Out of range issue', line: 99, suggestion: '' },
      { severity: 'info', message: 'Missing line issue', line: null, suggestion: '' },
    ]);

    const outOfRangeBtn = screen.getByRole('button', { name: /Out of range issue/i });
    expect(within(outOfRangeBtn).getByText('Line 99')).toBeInTheDocument();

    fireEvent.click(outOfRangeBtn);
    expect(outOfRangeBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('Line unavailable in source')).toBeInTheDocument();
    expect(screen.getByText('No matching line in submitted source')).toBeInTheDocument();

    const sourceRegion = screen.getByRole('region', { name: 'Submitted source code' });
    expect(sourceRegion.querySelectorAll('[data-highlighted="true"]')).toHaveLength(0);

    const missingLineBtn = screen.getByRole('button', { name: /Missing line issue/i });
    fireEvent.click(missingLineBtn);
    expect(missingLineBtn).toHaveAttribute('aria-pressed', 'true');
    expect(sourceRegion.querySelectorAll('[data-highlighted="true"]')).toHaveLength(0);
  });

  test('keeps submitted source snapshot intact when editor code changes after analysis', async () => {
    await runDebugAnalysis('first line\nsecond line', [
      { severity: 'warning', message: 'Check line 2', line: 2, suggestion: '' },
    ]);

    const textarea = screen.getByLabelText('Code to analyze');
    fireEvent.change(textarea, { target: { value: 'completely different' } });

    const findingButton = screen.getByRole('button', { name: /Check line 2/i });
    fireEvent.click(findingButton);

    const sourceRegion = screen.getByRole('region', { name: 'Submitted source code' });
    const highlightedRow = sourceRegion.querySelector('[data-highlighted="true"]');
    expect(highlightedRow).toHaveAttribute('data-line-number', '2');
    expect(within(highlightedRow).getByText('second line')).toBeInTheDocument();
  });
});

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
  return Array.from(host.querySelectorAll('button')).find((btn) =>
    pattern.test(btn.textContent || '')
  );
}

describe('DevFabric request cancellation', () => {
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    global.fetch = jest.fn();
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
