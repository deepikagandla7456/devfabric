import '@testing-library/jest-dom';
import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import App from './App';

describe('DevFabric App', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem('devfabric.quick-start.dismissed', 'true');
    window.matchMedia = (query) => ({
      matches: false,
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    });
    if (!HTMLDialogElement.prototype.showModal) {
      HTMLDialogElement.prototype.showModal = function () {
        this.open = true;
      };
    }
    if (!HTMLDialogElement.prototype.close) {
      HTMLDialogElement.prototype.close = function () {
        this.open = false;
        this.dispatchEvent(new Event('close'));
      };
    }
    global.fetch = jest.fn().mockImplementation((url) => {
      if (url === '/api/health') {
        return Promise.resolve({
          ok: true,
          json: async () => ({ status: 'ok', auth_required: false }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({}),
      });
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('switches operations and toggles extra context input', () => {
    render(<App />);

    const explainBtn = screen.getByRole('button', { name: /^Explain Code/i });
    const generateTestsBtn = screen.getByRole('button', { name: /^Generate Tests/i });
    const findBugsBtn = screen.getByRole('button', { name: /^Find Bugs/i });

    expect(explainBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(/Extra context/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Explain Code/i })).toBeInTheDocument();

    fireEvent.click(generateTestsBtn);
    expect(generateTestsBtn).toHaveAttribute('aria-pressed', 'true');
    expect(explainBtn).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByLabelText(/Extra context/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Generate Tests/i })).toBeInTheDocument();

    fireEvent.click(findBugsBtn);
    expect(findBugsBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(/Extra context/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Find Bugs/i })).toBeInTheDocument();
  });

  test('switches languages and loads sample snippets', () => {
    render(<App />);

    const languageSelect = screen.getByLabelText(/Programming language/i);
    const codeInput = screen.getByLabelText(/Code to analyze/i);
    const loadSampleBtn = screen.getByRole('button', { name: /Load sample/i });

    expect(languageSelect).toHaveValue('python');
    expect(codeInput.value.length).toBeGreaterThan(0);

    fireEvent.change(codeInput, { target: { value: '' } });
    expect(codeInput).toHaveValue('');

    fireEvent.change(languageSelect, { target: { value: 'javascript' } });
    fireEvent.click(loadSampleBtn);
    expect(codeInput.value.length).toBeGreaterThan(0);
  });

  test('shows validation error and skips analyze fetch when code input is empty', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
    fireEvent.change(codeInput, { target: { value: '   ' } });
    global.fetch.mockClear();

    fireEvent.click(screen.getByRole('button', { name: /Run Explain Code/i }));

    expect(screen.getAllByRole('alert')[0]).toHaveTextContent(
      'Please paste or load a code snippet before running DevFabric.'
    );
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('renders explain API success response with analysis and suggestions', async () => {
    global.fetch.mockImplementation((url) => {
      if (url === '/api/ai/explain') {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            analysis: 'Detected 1 function: add(a, b).',
            suggestions: ['Add type annotations', 'Add a docstring'],
            metadata: { provider: 'local-analyzer' },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ status: 'ok', auth_required: false }),
      });
    });

    render(<App />);

    const contextInput = screen.getByLabelText(/Extra context/i);
    fireEvent.change(contextInput, { target: { value: 'math helper' } });
    fireEvent.click(screen.getByRole('button', { name: /Run Explain Code/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Detected 1 function: add(a, b).').length).toBeGreaterThan(0);
    });

    expect(screen.getAllByText('Local Static Analyzer').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Code Quality Suggestions').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Add type annotations').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Add a docstring').length).toBeGreaterThan(0);
  });

  test('displays live line and character counts and warns near or over limit', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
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

  test('skip link targets and focuses main content', () => {
    render(<App />);
    const link = screen.getByText('Skip to main content');
    const main = screen.getByRole('main');
    expect(link).toHaveAttribute('href', '#main-content');
    expect(main).toHaveAttribute('id', 'main-content');
    fireEvent.click(link);
    expect(document.activeElement).toBe(main);
  });

  test('runs the selected operation with Ctrl+Enter shortcut', async () => {
    global.fetch.mockImplementation((url) => {
      if (url === '/api/ai/explain') {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            analysis: 'Shortcut triggered analysis.',
            suggestions: [],
            metadata: { provider: 'local-analyzer' },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ status: 'ok', auth_required: false }),
      });
    });

    render(<App />);
    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true });

    await waitFor(() => {
      expect(screen.getAllByText('Shortcut triggered analysis.').length).toBeGreaterThan(0);
    });
  });
});
