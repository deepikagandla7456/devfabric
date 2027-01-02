import React from 'react';
import { fireEvent, render, screen, waitFor, act } from '@testing-library/react';
import App from './App';
import { readEventStream } from './readEventStream';
import { readHistory } from './AnalysisHistory';

jest.mock('./readEventStream', () => ({ readEventStream: jest.fn() }));

const json = (body, status = 200) => ({
  ok: status < 400, status, json: async () => body,
});

test('discovers authentication, sends the saved key, and isolates cached results when the key changes', async () => {
  global.fetch = jest.fn(async (url) => url === '/api/health'
    ? json({ auth_required: true })
    : json({ analysis: 'Authenticated result', suggestions: [] }));
  render(<App />);
  const key = await screen.findByLabelText('API key (required for this deployment)');
  fireEvent.change(key, { target: { value: 'first-test-key' } });
  fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));
  await screen.findByText('Authenticated result');
  expect(global.fetch).toHaveBeenLastCalledWith('/api/ai/explain', expect.objectContaining({
    headers: expect.objectContaining({ Authorization: 'Bearer first-test-key' }),
  }));
  expect(sessionStorage.getItem('devfabric_api_key')).toBe('first-test-key');
  fireEvent.change(key, { target: { value: 'second-test-key' } });
  fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));
  await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(3));
  expect(global.fetch).toHaveBeenLastCalledWith('/api/ai/explain', expect.objectContaining({
    headers: expect.objectContaining({ Authorization: 'Bearer second-test-key' }),
  }));
});

test('polls a queued background job and displays its final result', async () => {
  global.fetch = jest.fn(async (url) => {
    if (url === '/api/health') return json({ auth_required: false });
    if (url === '/api/jobs/analyze') return json({ job_id: 'job-1', status: 'queued', progress: 0 });
    return json({ job_id: 'job-1', status: 'completed', progress: 100, result: { analysis: 'Job result', suggestions: [] } });
  });
  render(<App />);
  fireEvent.click(screen.getByLabelText('Run as tracked background job'));
  fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));
  await screen.findByText('Job result');
  expect(global.fetch).toHaveBeenCalledWith('/api/jobs/analyze', expect.objectContaining({ method: 'POST' }));
  expect(global.fetch).toHaveBeenCalledWith('/api/jobs/job-1', expect.objectContaining({ signal: expect.any(AbortSignal) }));
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
  expect(readHistory()).toHaveLength(1);
});

test('cancels a queued job on the server and stops its polling', async () => {
  jest.useFakeTimers();
  try {
    global.fetch = jest.fn(async (url) => url === '/api/health'
      ? json({ auth_required: false })
      : json({ job_id: 'job-2', status: 'queued', progress: 0 }));
    render(<App />);
    fireEvent.click(screen.getByLabelText('Run as tracked background job'));
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' })));
    const submit = global.fetch.mock.calls.find(([url]) => url === '/api/jobs/analyze');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Job' }));
    await act(async () => jest.advanceTimersByTime(1000));
    expect(submit[1].signal.aborted).toBe(true);
    expect(global.fetch).toHaveBeenCalledWith('/api/jobs/job-2', expect.objectContaining({ method: 'DELETE' }));
    expect(global.fetch.mock.calls.some(([url, options]) => url === '/api/jobs/job-2' && options.method !== 'DELETE')).toBe(false);
    expect(screen.queryByText('Background Job')).not.toBeInTheDocument();
  } finally {
    jest.useRealTimers();
  }
});

test('replaces streamed deltas with the final result and records it once', async () => {
  global.fetch = jest.fn(async () => json({ auth_required: false }));
  readEventStream.mockImplementationOnce(async (_response, onEvent) => {
    onEvent('delta', { text: 'Partial result' });
    onEvent('result', { analysis: 'Final local fallback', suggestions: [], metadata: { provider: 'local-analyzer' } });
  });
  render(<App />);
  fireEvent.click(screen.getByLabelText('Stream explanations'));
  fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));
  await screen.findByText('Final local fallback');
  expect(global.fetch).toHaveBeenLastCalledWith('/api/ai/explain/stream', expect.objectContaining({ method: 'POST' }));
  expect(screen.queryByText('Partial result')).not.toBeInTheDocument();
  expect(readHistory()).toHaveLength(1);
  expect(readHistory()[0].response.analysis).toBe('Final local fallback');
});
