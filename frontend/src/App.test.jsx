import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import App from './App';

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
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        framework: 'jest',
        language: 'javascript',
        count: 1,
        tests: ["test('filterActiveUsers works', () => {\n  expect(true).toBe(true);\n});"],
        metadata: { provider: 'openai-compatible', model: 'gpt-4o-mini' },
      }),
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

    expect(global.fetch).toHaveBeenCalledWith('/api/ai/generate-tests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: screen.getByLabelText(/Code to analyze/i).value,
        language: 'javascript',
        framework: 'jest',
      }),
    });

    expect(screen.getByText('LLM: gpt-4o-mini')).toBeInTheDocument();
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
});
