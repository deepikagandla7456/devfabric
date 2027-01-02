import { withHealthResponse } from './testUtils/withHealthResponse';
import React from 'react';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import App from './App';
describe('App debug line highlighting', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    global.fetch = withHealthResponse(jest.fn());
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

    fireEvent.click(screen.getByRole('radio', { name: /Find Bugs/i }));
    const textarea = screen.getByLabelText('Code to analyze');
    fireEvent.change(textarea, { target: { value: codeText } });
    fireEvent.click(screen.getByRole('button', { name: /Run Find Bugs/i }));

    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'Submitted source code' })).toBeInTheDocument();
    });
  };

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
