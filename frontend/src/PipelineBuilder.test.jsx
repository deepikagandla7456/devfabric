import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PipelineBuilder from './PipelineBuilder';
import {
  createStep,
  moveStep,
  serializeStepForApi,
  validatePipelineDraft,
} from './pipelineBuilder';

describe('pipelineBuilder helpers', () => {
  test('moveStep reorders steps immutably and ignores out-of-bounds indices', () => {
    const steps = [
      createStep('select_rules', { id: 'a' }),
      createStep('filter_severity', { id: 'b' }),
      createStep('filter_line_range', { id: 'c' }),
    ];
    const reordered = moveStep(steps, 2, 0);
    expect(reordered.map((s) => s.id)).toEqual(['c', 'a', 'b']);
    expect(steps.map((s) => s.id)).toEqual(['a', 'b', 'c']);
    expect(moveStep(steps, 0, -1)).toBe(steps);
  });

  test('validatePipelineDraft checks required fields and line range bounds', () => {
    expect(validatePipelineDraft('', [])).toContain('Enter a pipeline name.');
    const badRange = [
      createStep('select_rules'),
      createStep('filter_line_range', { config: { start_line: 20, end_line: 5 } }),
    ];
    expect(validatePipelineDraft('My Pipeline', badRange).some((e) => e.includes('start line'))).toBe(true);
  });

  test('serializeStepForApi normalizes rule IDs and numeric line bounds', () => {
    const step = createStep('filter_line_range', {
      id: 'line-1',
      config: { start_line: '2', end_line: '15', include_file_level: true },
    });
    expect(serializeStepForApi(step)).toEqual({
      id: 'line-1',
      type: 'filter_line_range',
      name: 'Filter by Line Range',
      enabled: true,
      config: { start_line: 2, end_line: 15, include_file_level: true },
    });
  });
});

describe('PipelineBuilder component', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    global.fetch = jest.fn((url, options = {}) => {
      if (url.endsWith('/api/ai/pipelines/rules')) {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              count: 2,
              rules: [
                { rule_id: 'python.dangerous-eval-exec', name: 'Eval', severity: 'error', languages: ['python'] },
                { rule_id: 'python.print-call', name: 'Print', severity: 'info', languages: ['python'] },
              ],
            }),
        });
      }
      if (url.endsWith('/api/ai/pipelines') && (!options.method || options.method === 'GET')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ count: 0, pipelines: [] }),
        });
      }
      if (url.endsWith('/api/ai/pipelines') && options.method === 'POST') {
        const body = JSON.parse(options.body);
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ id: 'pipe-123', ...body }),
        });
      }
      if (url.includes('/api/ai/pipelines/pipe-123') && options.method === 'DELETE') {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ deleted: true, pipeline_id: 'pipe-123' }),
        });
      }
      if (url.endsWith('/api/ai/pipelines/run') && options.method === 'POST') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              pipeline_id: null,
              pipeline_name: 'Custom Security Pipeline',
              language: 'python',
              rules_checked: 2,
              count: 1,
              findings: [
                {
                  rule_id: 'python.dangerous-eval-exec',
                  severity: 'error',
                  message: 'Avoid eval()',
                  line: 2,
                  suggestion: 'Use ast.literal_eval',
                },
              ],
              steps: [
                {
                  step_id: 'step-select-default',
                  step_type: 'select_rules',
                  step_name: 'Select Rules',
                  enabled: true,
                  input_count: 0,
                  output_count: 2,
                  findings: [
                    { rule_id: 'python.dangerous-eval-exec', severity: 'error', message: 'Avoid eval()', line: 2, suggestion: '' },
                    { rule_id: 'python.print-call', severity: 'info', message: 'Print call', line: 4, suggestion: '' },
                  ],
                },
                {
                  step_id: 'step-severity-default',
                  step_type: 'filter_severity',
                  step_name: 'Filter by Severity',
                  enabled: true,
                  input_count: 2,
                  output_count: 1,
                  findings: [
                    { rule_id: 'python.dangerous-eval-exec', severity: 'error', message: 'Avoid eval()', line: 2, suggestion: '' },
                  ],
                },
              ],
            }),
        });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({ detail: 'Not found' }) });
    });
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  test('adds steps from palette and reorders by button and keyboard shortcut', async () => {
    render(<PipelineBuilder />);
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(2));

    // Default has 2 steps: Select Rules, Filter by Severity
    expect(screen.getByText('Pipeline Steps (2)')).toBeInTheDocument();

    // Add Filter by Line Range from palette
    fireEvent.click(screen.getByRole('button', { name: /\+ Filter by Line Range/i }));
    expect(screen.getByText('Pipeline Steps (3)')).toBeInTheDocument();

    // Move step 3 up via Up button
    fireEvent.click(screen.getByRole('button', { name: /Move Filter by Line Range up/i }));
    const listItems = screen.getAllByRole('listitem');
    expect(listItems[1]).toHaveAttribute('aria-label', 'Step 2: Filter by Line Range');

    // Move step 2 up to position 1 via Alt+ArrowUp keyboard shortcut
    fireEvent.keyDown(listItems[1], { key: 'ArrowUp', altKey: true });
    const afterKeyboard = screen.getAllByRole('listitem');
    expect(afterKeyboard[0]).toHaveAttribute('aria-label', 'Step 1: Filter by Line Range');
  });

  test('reorders steps via drag-and-drop events', async () => {
    render(<PipelineBuilder />);
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(2));
    const items = screen.getAllByRole('listitem');
    const dataTransfer = {
      effectAllowed: 'move',
      setData: jest.fn(),
      getData: jest.fn(() => ''),
    };

    fireEvent.dragStart(items[0], { dataTransfer });
    fireEvent.dragOver(items[1], { dataTransfer });
    fireEvent.drop(items[1], { dataTransfer });
    fireEvent.dragEnd(items[0], { dataTransfer });

    const reordered = screen.getAllByRole('listitem');
    expect(reordered[0]).toHaveAttribute('aria-label', 'Step 1: Filter by Severity');
    expect(reordered[1]).toHaveAttribute('aria-label', 'Step 2: Select Rules');
  });

  test('saves, deletes, and runs pipeline displaying per-step and final findings', async () => {
    render(<PipelineBuilder />);
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(2));

    fireEvent.click(screen.getByRole('button', { name: /Save Pipeline/i }));
    await waitFor(() => {
      expect(screen.getByText(/Saved pipeline "Custom Security Pipeline"/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Run Pipeline/i }));
    await waitFor(() => {
      expect(screen.getByText(/Final Findings \(1\)/i)).toBeInTheDocument();
    });
    expect(screen.getAllByText(/Avoid eval\(\)/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Step-by-Step Trace/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Delete saved pipeline Custom Security Pipeline/i }));
    await waitFor(() => {
      expect(screen.getByText(/Deleted saved pipeline/i)).toBeInTheDocument();
    });
  });
});
