import '@testing-library/jest-dom';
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

    const explainRadio = screen.getByRole('radio', { name: /Explain Code/i });
    const generateTestsRadio = screen.getByRole('radio', { name: /Generate Tests/i });
    const findBugsRadio = screen.getByRole('radio', { name: /Find Bugs/i });

    expect(explainRadio).toBeChecked();
    expect(screen.getByLabelText(/Optional context/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Explain Code/i })).toBeInTheDocument();

    fireEvent.click(generateTestsRadio);
    expect(generateTestsRadio).toBeChecked();
    expect(explainRadio).not.toBeChecked();
    expect(screen.queryByLabelText(/Optional context/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Generate Tests/i })).toBeInTheDocument();

    fireEvent.click(findBugsRadio);
    expect(findBugsRadio).toBeChecked();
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

    const alerts = screen.getAllByRole('alert');
    expect(
      alerts.some((el) =>
        el.textContent.includes('Please paste or load a code snippet before running DevFabric.')
      )
    ).toBe(true);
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

    expect(global.fetch).toHaveBeenCalledWith(
      '/api/ai/explain',
      expect.objectContaining({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code: screen.getByLabelText(/Code to analyze/i).value,
          query: 'explain',
          context: 'math helper',
          language: 'python',
        }),
      })
    );

    expect(screen.getByText('Local Static Analyzer')).toBeInTheDocument();
    expect(screen.getByText('Code Quality Suggestions')).toBeInTheDocument();
    expect(screen.getByText('Add type annotations')).toBeInTheDocument();
    expect(screen.getByText('Add a docstring')).toBeInTheDocument();
  });

  test('displays live line and character counts and warns near or over limit', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
    const initialLines = codeInput.value.split(/\r?\n/).length;
    const initialChars = codeInput.value.length;

    expect(
      screen.getByText(`${initialLines} lines · ${initialChars} / 50,000 characters`)
    ).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: '' } });
    expect(screen.getByText('0 lines · 0 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'print("hi")' } });
    expect(screen.getByText('1 line · 11 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(45000) } });
    expect(screen.getByText('1 line · 45,000 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByText('Approaching 50,000 character limit')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(50001) } });
    expect(screen.getByText('1 line · 50,001 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByText('Exceeds 50,000 character limit')).toBeInTheDocument();
    expect(codeInput).toHaveClass('input-error');
  });
});
