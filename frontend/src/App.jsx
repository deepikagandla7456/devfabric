import React, { useEffect, useRef, useState } from 'react';
import './App.css';

const SAMPLE_SNIPPETS = {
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

const OPERATIONS = [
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

function App() {
  const [code, setCode] = useState(SAMPLE_SNIPPETS.python);
  const [language, setLanguage] = useState('python');
  const [operation, setOperation] = useState('explain');
  const [context, setContext] = useState('');
  const [response, setResponse] = useState(null);
  const [resultType, setResultType] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [copiedBlockIndex, setCopiedBlockIndex] = useState(null);
  const copyBlockTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (copyBlockTimerRef.current) {
        clearTimeout(copyBlockTimerRef.current);
      }
    };
  }, []);

  const selectedOp = OPERATIONS.find((op) => op.id === operation) || OPERATIONS[0];

  const handleLanguageChange = (e) => {
    const nextLang = e.target.value;
    setLanguage(nextLang);
    setResponse(null);
    setError('');
    setCopiedBlockIndex(null);
  };

  const handleLoadSample = () => {
    setCode(SAMPLE_SNIPPETS[language] || SAMPLE_SNIPPETS.python);
    setError('');
  };

  const handleAnalyze = async () => {
    if (!code.trim()) {
      setError('Please paste or load a code snippet before running DevFabric.');
      return;
    }

    setLoading(true);
    setError('');
    setResponse(null);
    setCopied(false);
    setCopiedBlockIndex(null);
    if (copyBlockTimerRef.current) {
      clearTimeout(copyBlockTimerRef.current);
      copyBlockTimerRef.current = null;
    }

    const payload =
      operation === 'generate-tests'
        ? {
            code,
            language,
            framework: language === 'python' ? 'pytest' : 'jest',
          }
        : {
            code,
            query: operation,
            context,
            language,
          };

    try {
      const res = await fetch(selectedOp.endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));

      if (!res.ok) {
        const detail =
          typeof data.detail === 'string'
            ? data.detail
            : Array.isArray(data.detail)
              ? data.detail.map((d) => d.msg).join('; ')
              : `Request failed with status ${res.status}`;
        throw new Error(detail);
      }

      setResultType(operation);
      setResponse(data);
    } catch (err) {
      setError(
        err.message ||
          'Unable to reach the DevFabric API. Make sure the backend server is running.'
      );
    } finally {
      setLoading(false);
    }
  };

  const getCopyText = () => {
    if (!response) return '';
    if (resultType === 'explain') {
      return response.analysis || '';
    }
    if (resultType === 'generate-tests') {
      return (response.tests || []).join('\n\n');
    }
    return (response.issues || []).join('\n');
  };

  const handleCopy = async () => {
    const text = getCopyText();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError('Could not copy output to clipboard in this browser context.');
    }
  };

  const handleCopyBlock = async (testCode, index) => {
    if (!testCode) return;
    try {
      await navigator.clipboard.writeText(testCode);
      if (copyBlockTimerRef.current) {
        clearTimeout(copyBlockTimerRef.current);
      }
      setCopiedBlockIndex(index);
      copyBlockTimerRef.current = setTimeout(() => {
        setCopiedBlockIndex(null);
        copyBlockTimerRef.current = null;
      }, 2000);
    } catch {
      setError('Could not copy output to clipboard in this browser context.');
    }
  };

  const providerLabel =
    response?.metadata?.provider === 'openai-compatible'
      ? `LLM: ${response.metadata.model || 'OpenAI-compatible'}`
      : 'Local Static Analyzer';

  return (
    <div className="app">
      <header className="hero" id="top">
        <h1>DevFabric</h1>
        <p className="subtitle">
          Open-source AI-powered Developer Experience Platform for code understanding,
          debugging, automated test generation, and code quality checks.
        </p>
      </header>

      <main className="container">
        <section className="card" id="operations">
          <div className="card-header">
            <h2>1. Choose Operation</h2>
          </div>
          <div className="op-grid" role="radiogroup" aria-label="Analysis operation">
            {OPERATIONS.map((op) => (
              <button
                key={op.id}
                type="button"
                className={`op-card ${operation === op.id ? 'active' : ''}`}
                onClick={() => setOperation(op.id)}
                aria-pressed={operation === op.id}
              >
                <span className="op-title">{op.label}</span>
                <span className="op-desc">{op.description}</span>
              </button>
            ))}
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <h2>2. Source Code</h2>
            <div className="controls">
              <select
                aria-label="Programming language"
                value={language}
                onChange={handleLanguageChange}
              >
                <option value="python">Python</option>
                <option value="javascript">JavaScript</option>
                <option value="typescript">TypeScript</option>
              </select>
              <button type="button" className="btn-secondary" onClick={handleLoadSample}>
                Load Sample
              </button>
            </div>
          </div>

          <textarea
            aria-label="Code to analyze"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="Paste your source code here..."
            rows={12}
            spellCheck={false}
          />

          {operation !== 'generate-tests' && (
            <div className="context-row">
              <label htmlFor="context-input">Optional context</label>
              <input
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
              className="btn-primary"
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

        {response && (
          <section className="card response" aria-live="polite">
            <div className="card-header">
              <div className="response-title">
                <h2>Result</h2>
                <span className="provider-badge">{providerLabel}</span>
              </div>
              <button type="button" className="btn-secondary" onClick={handleCopy}>
                {copied ? 'Copied!' : 'Copy Output'}
              </button>
            </div>

            {resultType === 'explain' && (
              <>
                <pre className="output-block">{response.analysis}</pre>
                {Array.isArray(response.suggestions) && response.suggestions.length > 0 && (
                  <div className="suggestions">
                    <h3>Code Quality Suggestions</h3>
                    <ul>
                      {response.suggestions.map((suggestion, index) => (
                        <li key={index}>{suggestion}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}

            {resultType === 'generate-tests' && (
              <>
                <p className="result-meta">
                  Generated <strong>{response.count}</strong> {response.framework} test block(s)
                  for {response.language}.
                </p>
                {(response.tests || []).map((testCode, index) => (
                  <div className="test-block" key={index}>
                    <button
                      type="button"
                      className={`btn-copy-block${copiedBlockIndex === index ? ' copied' : ''}`}
                      onClick={() => handleCopyBlock(testCode, index)}
                      aria-label={
                        copiedBlockIndex === index
                          ? `Copied test block ${index + 1}`
                          : `Copy test block ${index + 1}`
                      }
                    >
                      {copiedBlockIndex === index ? 'Copied' : 'Copy'}
                    </button>
                    <pre className="output-block">{testCode}</pre>
                  </div>
                ))}
              </>
            )}

            {resultType === 'debug' && (
              <>
                {response.count === 0 ? (
                  <div className="alert-success">
                    No obvious static bugs or anti-patterns detected.
                  </div>
                ) : (
                  <div className="issue-list">
                    {(response.details || []).map((item, index) => (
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
      </main>

      <footer className="footer">
        <div className="footer-inner">
          <div className="footer-brand">
            <a className="footer-logo" href="#top">
              DevFabric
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
                    href="https://github.com/deepikagandla7456/devfabric"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    GitHub repository
                  </a>
                </li>
                <li>
                  <a
                    href="https://github.com/deepikagandla7456/devfabric/blob/main/.github/CONTRIBUTING.md"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Contributing
                  </a>
                </li>
                <li>
                  <a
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
                  <a href="/docs" target="_blank" rel="noopener noreferrer">
                    API documentation
                  </a>
                </li>
                <li>
                  <a href="/api/health" target="_blank" rel="noopener noreferrer">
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
    </div>
  );
}

export default App;
