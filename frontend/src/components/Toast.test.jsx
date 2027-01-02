import { withHealthResponse } from '../testUtils/withHealthResponse';
import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { ToastContainer } from './Toast';
import App from '../App';

describe('ToastContainer', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  test('renders nothing when there are no toasts', () => {
    const { container } = render(<ToastContainer toasts={[]} onDismiss={jest.fn()} />);
    expect(container.firstChild).toBeNull();
  });

  test('renders accessible roles for info and error toasts', () => {
    const toasts = [
      { id: 1, message: 'Sample loaded', type: 'info' },
      { id: 2, message: 'Request failed', type: 'error' },
    ];
    render(<ToastContainer toasts={toasts} onDismiss={jest.fn()} />);

    const region = screen.getByRole('region', { name: 'Notifications' });
    expect(region).toBeInTheDocument();

    const statusToast = screen.getByRole('status');
    expect(statusToast).toHaveTextContent('Sample loaded');
    expect(statusToast).toHaveAttribute('aria-live', 'polite');

    const alertToast = screen.getByRole('alert');
    expect(alertToast).toHaveTextContent('Request failed');
    expect(alertToast).toHaveAttribute('aria-live', 'assertive');
  });

  test('auto-dismisses toast after 2500ms by default', () => {
    const onDismiss = jest.fn();
    render(
      <ToastContainer
        toasts={[{ id: 7, message: 'Copied!', type: 'success' }]}
        onDismiss={onDismiss}
      />
    );

    act(() => {
      jest.advanceTimersByTime(2499);
    });
    expect(onDismiss).not.toHaveBeenCalled();

    act(() => {
      jest.advanceTimersByTime(1);
    });
    expect(onDismiss).toHaveBeenCalledWith(7);
  });

  test('dismisses toast immediately when close button is clicked', () => {
    const onDismiss = jest.fn();
    render(
      <ToastContainer
        toasts={[{ id: 3, message: 'History cleared', type: 'info' }]}
        onDismiss={onDismiss}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }));
    expect(onDismiss).toHaveBeenCalledWith(3);
  });
});

describe('App toast notifications', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('shows toast when loading a sample snippet', () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Load Sample' }));

    const status = screen.getByRole('status');
    expect(status).toHaveTextContent('Python sample snippet loaded.');
  });

  test('shows error toast when running analysis with empty code', () => {
    render(<App />);
    const textarea = screen.getByLabelText('Code to analyze');
    fireEvent.change(textarea, { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));

    const alerts = screen.getAllByRole('alert');
    expect(alerts.some((el) => el.textContent.includes('Please paste or load a code snippet'))).toBe(
      true
    );
    expect(screen.getByRole('region', { name: 'Notifications' })).toHaveTextContent(
      'Please paste or load a code snippet before running DevFabric.'
    );
  });

  test('shows success toast when copying output', async () => {
    global.fetch = withHealthResponse(jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        analysis: 'Sample analysis output',
        suggestions: [],
        metadata: { provider: 'local' },
      }),
    }));

    Object.assign(navigator, {
      clipboard: {
        writeText: jest.fn().mockResolvedValue(undefined),
      },
    });

    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Run Explain Code' }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Copy Output' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Copy Output' }));

    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent('Output copied to clipboard.');
    });
  });
});
