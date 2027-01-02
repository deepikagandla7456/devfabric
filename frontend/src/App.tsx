import React, { useCallback, useEffect, useRef, useState } from 'react';
import './App.css';
import './interactions.css';
import './scrollbars.css';
import AnalysisHistory, {
  HISTORY_KEY,
  HISTORY_LIMIT,
  readHistory,
} from './AnalysisHistory';
import BrandMark from './BrandMark';
import HeroBackdrop from './HeroBackdrop';
import HowItWorks from './HowItWorks';
import KeyboardShortcuts from './KeyboardShortcuts';
import TryItNow from './TryItNow';
import { CODE_EXAMPLES, EXAMPLE_CATEGORIES } from './codeExamples';
import { ToastContainer } from './components/Toast';
import { debounce } from './debounce';
import { createResponseCache, responseCacheKey } from './responseCache';
import {
  AIResponse,
  AnalysisResult,
  ApiErrorResponse,
  CodeQuery,
  DebugResponse,
  OperationId,
  SupportedLanguage,
  TestGeneration,
  TestGenerationResponse,
} from './types';

interface OperationOption {
  id: OperationId;
  label: string;
  description: string;
  endpoint: string;
}

interface ToastItem {
  id: number;
  message: string;
  type: 'info' | 'success' | 'warning' | 'error';
  duration: number;
}

interface HistoryEntry {
  id: string;
  timestamp: string;
  operation: OperationId;
  language: SupportedLanguage;
  context: string;
  code: string;
  response: AIResponse | TestGenerationResponse | DebugResponse;
}

const MAX_CODE_LENGTH = 50000;
const CODE_LENGTH_WARNING_THRESHOLD = 0.9;

const SAMPLE_SNIPPETS: Record<string, string> = {
  python: `def fetch_user_scores(users=[]):
    """Calculate average score for each user."""
    results = {}
    for user in users:
        try:
            score = eval(user["score_expr"])
            if score == None:
                continue
            print("Processing", user["name"])
            results[user["name"]] = score
        except:
            pass
    return results`,
  javascript: `function filterActiveUsers(users) {
  if (users == null) {
    console.log("No users provided");
    return [];
  }
  return users.filter((u) => u.active == true);
}`,
  typescript: `interface Task {
  id: number;
  title: string;
  done: boolean;
}

export function getPendingTasks(tasks: Task[]): Task[] {
  console.log("Filtering pending tasks:", tasks.length);
  return tasks.filter((task) => !task.done);
}`,
};

const OPERATIONS: OperationOption[] = [
  {
    id: 'explain',
    label: 'Explain Code',
    description: 'Break down structure, logic, and quality suggestions',
    endpoint: '/api/ai/explain',
  },
  {
    id: 'generate-tests',
    label: 'Generate Tests',
    description: 'Create unit test stubs and edge-case templates',
    endpoint: '/api/ai/generate-tests',
  },
  {
    id: 'debug',
    label: 'Find Bugs',
    description: 'Detect syntax errors, pitfalls, and anti-patterns',
    endpoint: '/api/ai/debug',
  },
];

function extractErrorMessage(data: ApiErrorResponse, status: number): string {
  if (typeof data.detail === 'string') {
    return data.detail;
  }
  if (Array.isArray(data.detail)) {
    return data.detail.map((d) => d.msg).join('; ');
  }
  return `Request failed with status ${status}`;
}

function App() {
  const [responseCache] = useState(() => createResponseCache());
  const [code, setCode] = useState<string>(SAMPLE_SNIPPETS.python);
  const [language, setLanguage] = useState<SupportedLanguage>('python');
  const [exampleId, setExampleId] = useState<string>('');
  const [operation, setOperation] = useState<OperationId>('explain');
  const [context, setContext] = useState<string>('');
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [error, setError] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);
  const [liveAnalysis, setLiveAnalysis] = useState<boolean>(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [history, setHistory] = useState<HistoryEntry[]>(readHistory);
  const [storageWarning, setStorageWarning] = useState<string>('');

  const nextToastId = useRef<number>(1);
  const activeRequest = useRef<AbortController | null>(null);
  const pendingLive = useRef<ReturnType<typeof debounce> | null>(null);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id));
  }, []);

  const showToast = useCallback(
    (
      message: string,
      type: 'info' | 'success' | 'warning' | 'error' = 'info',
      duration = 2500
    ) => {
      const id = nextToastId.current++;
      setToasts((prev) => [...prev.slice(-3), { id, message, type, duration }]);
    },
    []
  );

  useEffect(() => {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(history));
      setStorageWarning('');
    } catch {
      setStorageWarning('Browser storage is unavailable or full. History may not persist.');
    }
  }, [history]);

  const selectedOp = OPERATIONS.find((op) => op.id === operation) || OPERATIONS[0];
  const charCount = code.length;
  const lineCount = code ? code.split(/\r?\n/).length : 0;
  const isOverLimit = charCount > MAX_CODE_LENGTH;
  const isNearLimit =
    !isOverLimit && charCount >= MAX_CODE_LENGTH * CODE_LENGTH_WARNING_THRESHOLD;
  const limitStatusClass = isOverLimit ? 'error' : isNearLimit ? 'warning' : '';
  const limitWarningText = isOverLimit
    ? `Exceeds ${MAX_CODE_LENGTH.toLocaleString('en-US')} character limit`
    : isNearLimit
      ? `Approaching ${MAX_CODE_LENGTH.toLocaleString('en-US')} character limit`
      : '';

  const openHistory = (entry: HistoryEntry) => {
    setCode(entry.code);
    setLanguage(entry.language);
    setOperation(entry.operation);
    setContext(entry.context);
    if (entry.operation === 'explain') {
      setResult({ type: 'explain', data: entry.response as AIResponse });
    } else if (entry.operation === 'generate-tests') {
      setResult({ type: 'generate-tests', data: entry.response as TestGenerationResponse });
    } else {
      setResult({ type: 'debug', data: entry.response as DebugResponse });
    }
    setError('');
    setCopied(false);
  };

  const handleLanguageChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const nextLang = e.target.value as SupportedLanguage;
    setLanguage(nextLang);
    setExampleId('');
    setResult(null);
    setError('');
  };

  const handleExampleChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const example = CODE_EXAMPLES.find((item) => item.id === e.target.value);
    if (!example) return;
    const isDefaultOrKnown =
      !code.trim() ||
      Object.values(SAMPLE_SNIPPETS).includes(code) ||
      CODE_EXAMPLES.some((item) => item.code === code);
    if (!isDefaultOrKnown && !window.confirm('Replace your edited code with this example?')) {
      return;
    }
    setCode(example.code);
    setExampleId(example.id);
    setResult(null);
    setError('');
  };

  const handleLoadSample = () => {
    setCode(SAMPLE_SNIPPETS[language] || SAMPLE_SNIPPETS.python);
    setExampleId('');
    setError('');
    const langLabel = language.charAt(0).toUpperCase() + language.slice(1);
    showToast(`${langLabel} sample snippet loaded.`, 'info');
  };

  const runAnalysis = useCallback(
    async (
      params: {
        code: string;
        language: SupportedLanguage;
        operation: OperationId;
        context: string;
      },
      controller: AbortController = new AbortController()
    ) => {
      if (!params.code.trim()) {
        const msg = 'Please paste or load a code snippet before running DevFabric.';
        setError(msg);
        showToast(msg, 'error');
        return;
      }

      const opConfig = OPERATIONS.find((op) => op.id === params.operation) || OPERATIONS[0];

      activeRequest.current?.abort();
      activeRequest.current = controller;
      setLoading(true);
      setError('');
      setResult(null);
      setCopied(false);

      const payload: CodeQuery | TestGeneration =
        params.operation === 'generate-tests'
          ? {
              code: params.code,
              language: params.language,
              framework: params.language === 'python' ? 'pytest' : 'jest',
            }
          : {
              code: params.code,
              query: params.operation,
              context: params.context,
              language: params.language,
            };

      const cacheKey = responseCacheKey(opConfig.endpoint, payload);
      const cached = responseCache.get(cacheKey);
      if (cached !== undefined) {
        if (params.operation === 'explain') {
          setResult({ type: 'explain', data: cached as AIResponse });
        } else if (params.operation === 'generate-tests') {
          setResult({ type: 'generate-tests', data: cached as TestGenerationResponse });
        } else {
          setResult({ type: 'debug', data: cached as DebugResponse });
        }
        setLoading(false);
        return;
      }

      try {
        const res = await fetch(opConfig.endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: controller.signal,
        });

        if (controller.signal.aborted || activeRequest.current !== controller) {
          return;
        }

        const rawData: unknown = await res.json().catch(() => ({}));

        if (controller.signal.aborted || activeRequest.current !== controller) {
          return;
        }

        if (!res.ok) {
          const errData =
            rawData && typeof rawData === 'object' ? (rawData as ApiErrorResponse) : {};
          throw new Error(extractErrorMessage(errData, res.status));
        }

        responseCache.set(cacheKey, rawData);

        if (params.operation === 'explain') {
          setResult({ type: 'explain', data: rawData as AIResponse });
        } else if (params.operation === 'generate-tests') {
          setResult({ type: 'generate-tests', data: rawData as TestGenerationResponse });
        } else {
          setResult({ type: 'debug', data: rawData as DebugResponse });
        }

        const timestamp = new Date().toISOString();
        const entry: HistoryEntry = {
          id: `${timestamp}-${Math.random().toString(36).slice(2)}`,
          timestamp,
          operation: params.operation,
          language: params.language,
          context: params.context,
          code: params.code,
          response: rawData as AIResponse | TestGenerationResponse | DebugResponse,
        };
        setHistory((previous) => [entry, ...previous].slice(0, HISTORY_LIMIT));
      } catch (err) {
        if (
          (err instanceof Error && err.name === 'AbortError') ||
          controller.signal.aborted ||
          activeRequest.current !== controller
        ) {
          return;
        }
        const message =
          err instanceof Error && err.message
            ? err.message
            : 'Unable to reach the DevFabric API. Make sure the backend server is running.';
        setError(message);
        showToast(message, 'error');
      } finally {
        if (activeRequest.current === controller) {
          activeRequest.current = null;
          setLoading(false);
        }
      }
    },
    [responseCache, showToast]
  );

  useEffect(() => {
    if (!liveAnalysis || !code.trim()) return undefined;
    let controller: AbortController | undefined;
    const schedule = debounce(() => {
      controller = new AbortController();
      runAnalysis({ code, language, operation, context }, controller);
    }, 400);
    pendingLive.current = schedule;
    schedule();
    return () => {
      schedule.cancel();
      controller?.abort();
      if (pendingLive.current === schedule) pendingLive.current = null;
    };
  }, [liveAnalysis, code, language, operation, context, runAnalysis]);

  useEffect(
    () => () => {
      activeRequest.current?.abort();
      activeRequest.current = null;
    },
    []
  );

  const handleAnalyze = useCallback(() => {
    pendingLive.current?.cancel();
    runAnalysis({ code, language, operation, context });
  }, [code, language, operation, context, runAnalysis]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key !== 'Enter' ||
        !(event.ctrlKey || event.metaKey) ||
        event.altKey ||
        event.shiftKey ||
        event.repeat ||
        event.isComposing ||
        document.querySelector('dialog[open]')
      ) {
        return;
      }
      event.preventDefault();
      if (!loading) {
        handleAnalyze();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleAnalyze, loading]);

  const getCopyText = (): string => {
    if (!result) return '';
    if (result.type === 'explain') {
      return result.data.analysis || '';
    }
    if (result.type === 'generate-tests') {
      return (result.data.tests || []).join('\n\n');
    }
    return (result.data.issues || []).join('\n');
  };

  const handleCopy = async () => {
    const text = getCopyText();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      showToast('Output copied to clipboard.', 'success');
      setTimeout(() => setCopied(false), 2000);
    } catch {
      const msg = 'Could not copy output to clipboard in this browser context.';
      setError(msg);
      showToast(msg, 'error');
    }
  };

  const providerLabel =
    result?.data.metadata?.provider === 'openai-compatible'
      ? `LLM: ${result.data.metadata.model || 'OpenAI-compatible'}`
      : 'Local Static Analyzer';

  return (
    <div className="app">
      <header className="hero" id="top">
        <HeroBackdrop />
        <div className="hero-content">
          <div className="brand-lockup">
            <BrandMark />
          </div>
          <h1>DevFabric</h1>
          <p className="subtitle">
            Open-source AI-powered Developer Experience Platform for code understanding,
            debugging, automated test generation, and code quality checks.
          </p>
        </div>
        <KeyboardShortcuts />
      </header>

      <div className="workspace-layout">
        <AnalysisHistory
          entries={history}
          onOpen={openHistory}
          onClear={() => setHistory([])}
          loading={loading}
          storageWarning={storageWarning}
        />

        <main className="container">
          <HowItWorks />

          <section className="card" id="operations" tabIndex={-1}>
            <div className="card-header">
              <h2>1. Choose Operation</h2>
            </div>
            <div className="op-grid" role="radiogroup" aria-label="Analysis operation">
              {OPERATIONS.map((op) => (
                <label
                  key={op.id}
                  className={`op-card transition-interactive hover-lift ${
                    operation === op.id ? 'active' : ''
                  }`}
                  aria-pressed={operation === op.id}
                >
                  <input
                    className="op-radio transition-interactive"
                    type="radio"
                    name="operation"
                    value={op.id}
                    checked={operation === op.id}
                    onChange={() => setOperation(op.id)}
                    aria-labelledby={`operation-${op.id}-title`}
                    aria-describedby={`operation-${op.id}-description`}
                  />
                  <span className="op-title" id={`operation-${op.id}-title`}>
                    {op.label}
                  </span>
                  <span className="op-desc" id={`operation-${op.id}-description`}>
                    {op.description}
                  </span>
                </label>
              ))}
            </div>
          </section>

          <section className="card">
            <div className="card-header">
              <h2>2. Source Code</h2>
              <div className="controls">
                <select
                  className="transition-interactive"
                  aria-label="Programming language"
                  value={language}
                  onChange={handleLanguageChange}
                >
                  <option value="python">Python</option>
                  <option value="javascript">JavaScript</option>
                  <option value="typescript">TypeScript</option>
                </select>
                <select
                  className="transition-interactive"
                  aria-label="Code examples"
                  value={exampleId}
                  onChange={handleExampleChange}
                >
                  <option value="" disabled>
                    Code Examples
                  </option>
                  {EXAMPLE_CATEGORIES.map((category) => (
                    <optgroup key={category} label={category}>
                      {CODE_EXAMPLES.filter(
                        (item) => item.language === language && item.category === category
                      ).map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
                <button
                  type="button"
                  className="btn-secondary transition-interactive hover-press"
                  onClick={handleLoadSample}
                >
                  Load Sample
                </button>
              </div>
            </div>

            <textarea
              className={`transition-interactive${isOverLimit ? ' input-error' : ''}`}
              aria-label="Code to analyze"
              value={code}
              onChange={(e) => {
                setCode(e.target.value);
                setExampleId('');
              }}
              placeholder="Paste your source code here..."
              rows={12}
              spellCheck={false}
            />

            <div className={`editor-meta ${limitStatusClass}`.trim()}>
              <span className="editor-counts">
                {lineCount} {lineCount === 1 ? 'line' : 'lines'} ·{' '}
                {charCount.toLocaleString('en-US')} / {MAX_CODE_LENGTH.toLocaleString('en-US')}{' '}
                characters
              </span>
              {limitWarningText && (
                <span className="editor-warning" role="status">
                  {limitWarningText}
                </span>
              )}
            </div>

            <label className="live-analysis-option">
              <input
                className="transition-interactive"
                type="checkbox"
                checked={liveAnalysis}
                onChange={(e) => setLiveAnalysis(e.target.checked)}
              />
              Live analysis
            </label>

            {operation !== 'generate-tests' && (
              <div className="context-row">
                <label htmlFor="context-input">Optional context</label>
                <input
                  className="transition-interactive"
                  id="context-input"
                  type="text"
                  value={context}
                  onChange={(e) => setContext(e.target.value)}
                  placeholder="e.g., FastAPI route handler, homework helper, performance review..."
                />
              </div>
            )}

            <div className="action-row">
              <button
                type="button"
                className="btn-primary transition-interactive hover-press"
                onClick={handleAnalyze}
                disabled={loading}
              >
                {loading ? 'Analyzing...' : `Run ${selectedOp.label}`}
              </button>
            </div>
          </section>

          {error && (
            <div className="alert-error" role="alert">
              <strong>Error:</strong> {error}
            </div>
          )}

          {toasts.length === 0 && (
            <span className="sr-only" role="status">
              {copied
                ? 'Output copied to clipboard.'
                : loading
                  ? 'Analyzing.'
                  : result
                    ? 'Analysis complete.'
                    : ''}
            </span>
          )}

          {result && (
            <section className="card response" aria-live="polite">
              <div className="card-header">
                <div className="response-title">
                  <h2>Result</h2>
                  <span className="provider-badge">{providerLabel}</span>
                </div>
                <button
                  type="button"
                  className="btn-secondary transition-interactive hover-press"
                  onClick={handleCopy}
                >
                  {copied ? 'Copied!' : 'Copy Output'}
                </button>
              </div>

              {result.type === 'explain' && (
                <>
                  <pre className="output-block">{result.data.analysis}</pre>
                  {Array.isArray(result.data.suggestions) &&
                    result.data.suggestions.length > 0 && (
                      <div className="suggestions">
                        <h3>Code Quality Suggestions</h3>
                        <ul>
                          {result.data.suggestions.map((suggestion, index) => (
                            <li key={index}>{suggestion}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                </>
              )}

              {result.type === 'generate-tests' && (
                <>
                  <p className="result-meta">
                    Generated <strong>{result.data.count}</strong> {result.data.framework} test
                    block(s) for {result.data.language}.
                  </p>
                  {(result.data.tests || []).map((testCode, index) => (
                    <pre className="output-block" key={index}>
                      {testCode}
                    </pre>
                  ))}
                </>
              )}

              {result.type === 'debug' && (
                <>
                  {result.data.count === 0 ? (
                    <div className="alert-success">
                      No obvious static bugs or anti-patterns detected.
                    </div>
                  ) : (
                    <div className="issue-list">
                      {(result.data.details || []).map((item, index) => (
                        <div className={`issue-item severity-${item.severity}`} key={index}>
                          <div className="issue-meta">
                            <span className="severity-pill">{item.severity.toUpperCase()}</span>
                            {item.line && <span className="line-pill">Line {item.line}</span>}
                          </div>
                          <p className="issue-message">{item.message}</p>
                          {item.suggestion && (
                            <p className="issue-suggestion">Fix: {item.suggestion}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          <TryItNow />
        </main>
      </div>

      <footer className="footer">
        <div className="footer-inner">
          <div className="footer-brand">
            <a
              className="footer-logo brand-lockup transition-interactive interactive-link"
              href="#top"
            >
              <BrandMark /> <span>DevFabric</span>
            </a>
            <p>
              Open-source tools for understanding code, finding bugs, and generating tests.
            </p>
          </div>

          <nav className="footer-grid" aria-label="Footer">
            <div className="footer-column">
              <h2>Tools</h2>
              <ul>
                {OPERATIONS.map((op) => (
                  <li key={op.id}>
                    <a
                      className="transition-interactive interactive-link"
                      href="#operations"
                      onClick={() => setOperation(op.id)}
                    >
                      {op.label}
                    </a>
                  </li>
                ))}
              </ul>
            </div>

            <div className="footer-column">
              <h2>Community</h2>
              <ul>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="https://github.com/deepikagandla7456/devfabric"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    GitHub repository
                  </a>
                </li>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="https://github.com/deepikagandla7456/devfabric/blob/main/.github/CONTRIBUTING.md"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Contributing
                  </a>
                </li>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="https://github.com/deepikagandla7456/devfabric/issues"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Report an issue
                  </a>
                </li>
              </ul>
            </div>

            <div className="footer-column">
              <h2>Resources</h2>
              <ul>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="/docs"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    API documentation
                  </a>
                </li>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="/api/health"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    API health
                  </a>
                </li>
              </ul>
            </div>
          </nav>

          <div className="footer-bottom">
            <p>&copy; {new Date().getFullYear()} DevFabric &mdash; Open source.</p>
          </div>
        </div>
      </footer>

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}

export default App;
