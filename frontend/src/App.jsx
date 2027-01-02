import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './App.css';
import './interactions.css';
import './scrollbars.css';
import './SkipLink.css';
import CodeEditor from './CodeEditor';
import BrandMark from './BrandMark';
import HeroBackdrop from './HeroBackdrop';
import MobileNavigation from './MobileNavigation';
import PullToRefresh from './components/PullToRefresh';
import { ToastContainer } from './components/Toast';
import AnalysisVisualizations from './AnalysisVisualizations';
import { createResponseCache, responseCacheKey } from './responseCache';
import { createResultSnapshot, getChangedRequestFields, formatChangedFields } from './resultState';
import AnalysisHistory, { HISTORY_KEY, HISTORY_LIMIT, readHistory } from './AnalysisHistory';
import { debounce } from './debounce';
import { readEventStream } from './readEventStream';
import {
  hasReportedLine,
  resolveValidLineNumber,
  splitSourceLines,
} from './debugLines';
import {
  buildMarkdownReport,
  buildReportFilename,
  downloadMarkdownFile,
} from './reportExport';
import FeaturesSection from './FeaturesSection';
import HowItWorks from './HowItWorks';
import TryItNow from './TryItNow';
import QuickStart from './QuickStart';
import ResultsComparison from './ResultsComparison';
import KeyboardShortcuts, { ANALYZE_SHORTCUT, ShortcutBadge, ShortcutTooltip } from './KeyboardShortcuts';

import { CODE_EXAMPLES, EXAMPLE_CATEGORIES } from './codeExamples';

const MAX_CODE_LENGTH = 50000;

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

const TEST_FRAMEWORKS = {
  python: [
    { value: 'pytest', label: 'pytest' },
    { value: 'unittest', label: 'unittest' },
  ],
  javascript: [
    { value: 'jest', label: 'Jest' },
    { value: 'vitest', label: 'Vitest' },
    { value: 'mocha', label: 'Mocha' },
  ],
  typescript: [
    { value: 'jest', label: 'Jest' },
    { value: 'vitest', label: 'Vitest' },
    { value: 'mocha', label: 'Mocha' },
  ],
  java: [
    { value: 'junit', label: 'JUnit 5' },
  ],
  cpp: [
    { value: 'googletest', label: 'GoogleTest' },
  ],
  go: [
    { value: 'testing', label: 'Go testing' },
  ],
};

function formatFallbackDetail(detail) {
  if (typeof detail !== 'string') return '';
  const cleaned = detail
    .replace(/https?:\/\/\S+/gi, '[redacted-url]')
    .replace(/\bBearer\s+[A-Za-z0-9._-]+/gi, 'Bearer [redacted]')
    .replace(/\s+/g, ' ')
    .trim();
  if (!cleaned) return '';
  return cleaned.length > 160 ? `${cleaned.slice(0, 157)}...` : cleaned;
}

function App() {
  const [responseCache] = useState(createResponseCache);
  const [code, setCode] = useState(CODE_EXAMPLES[0].code);
  const [language, setLanguage] = useState('python');
  const [exampleId, setExampleId] = useState('');
  const [submittedCode, setSubmittedCode] = useState('');
  const [framework, setFramework] = useState('pytest');
  const [operation, setOperation] = useState('explain');
  const [context, setContext] = useState('');
  const [localOnly, setLocalOnly] = useState(false);
  const [response, setResponse] = useState(null);
  const [analyzedCode, setAnalyzedCode] = useState('');
  const [resultType, setResultType] = useState(null);
  const [resultSnapshot, setResultSnapshot] = useState(null);
  const [selectedFindingIndex, setSelectedFindingIndex] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const [copiedBlockIndex, setCopiedBlockIndex] = useState(null);
  const [toasts, setToasts] = useState([]);
  const nextToastId = useRef(1);
  const copyTimer = useRef(null);
  const blockCopyTimer = useRef(null);
  const downloadTimer = useRef(null);
  const [refreshing, setRefreshing] = useState(false);
  const [severityFilter, setSeverityFilter] = useState('all');
  const [useBackgroundJob, setUseBackgroundJob] = useState(false);
  const [activeJob, setActiveJob] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [apiKey, setApiKey] = useState(() => {
    try { return sessionStorage.getItem('devfabric_api_key') || ''; } catch { return ''; }
  });
  const dismissToast = useCallback((id) => setToasts(previous => previous.filter(toast => toast.id !== id)), []);
  const showToast = useCallback((message, type = 'info') => {
    setToasts(previous => [...previous.slice(-3), { id: nextToastId.current++, message, type, duration: 2500 }]);
  }, []);
  useEffect(() => () => {
    clearTimeout(copyTimer.current);
    clearTimeout(blockCopyTimer.current);
    clearTimeout(downloadTimer.current);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/health', { signal: controller.signal })
      .then(res => res.ok ? res.json() : null)
      .then(data => { if (!controller.signal.aborted && data) setAuthRequired(Boolean(data.auth_required)); })
      .catch(() => {});
    return () => controller.abort();
  }, []);
  const handleApiKeyChange = (value) => {
    setApiKey(value);
    try {
      if (value) sessionStorage.setItem('devfabric_api_key', value);
      else sessionStorage.removeItem('devfabric_api_key');
    } catch { /* Storage can be unavailable in private contexts. */ }
  };
  const [history, setHistory] = useState(readHistory);
  const [storageWarning, setStorageWarning] = useState('');

  useEffect(() => {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(history));
      setStorageWarning('');
    } catch {
      setStorageWarning('Browser storage is unavailable or full. History may not persist.');
    }
  }, [history]);

  const openHistory = (entry) => {
    setCode(entry.code);
    setLanguage(entry.language);
    setOperation(entry.operation);
    setContext(entry.context);
    setResultType(entry.operation);
    setResponse(entry.response);
    setSubmittedCode(entry.code);
    setAnalyzedCode(entry.code);
    setResultSnapshot(createResultSnapshot({ ...entry, operationLabel: OPERATIONS.find(op => op.id === entry.operation)?.label, data: entry.response }));
    setError('');
    setCopied(false);
  };
  const [downloaded, setDownloaded] = useState(false);
  const [liveAnalysis, setLiveAnalysis] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [streamActive, setStreamActive] = useState(false);
  const activeRequest = useRef(null);
  const pendingLive = useRef(null);

  const sourceLineRefs = useRef({});
  const findingButtonRefs = useRef([]);

  const selectedOp = OPERATIONS.find((op) => op.id === operation) || OPERATIONS[0];

  const submittedLines = useMemo(
    () => splitSourceLines(submittedCode),
    [submittedCode]
  );

  const debugDetails = useMemo(
    () =>
      resultType === 'debug' && Array.isArray(response?.details)
        ? response.details
        : [],
    [resultType, response]
  );

  const reportedLineSet = useMemo(() => {
    const lines = new Set();
    for (const item of debugDetails) {
      const validLine = resolveValidLineNumber(item?.line, submittedLines.length);
      if (validLine !== null) {
        lines.add(validLine);
      }
    }
    return lines;
  }, [debugDetails, submittedLines.length]);

  const selectedFinding =
    selectedFindingIndex !== null && debugDetails[selectedFindingIndex]
      ? debugDetails[selectedFindingIndex]
      : null;

  const highlightedLine = selectedFinding
    ? resolveValidLineNumber(selectedFinding.line, submittedLines.length)
    : null;

  useEffect(() => {
    if (highlightedLine === null) {
      return;
    }
    const lineElement = sourceLineRefs.current[highlightedLine];
    if (lineElement && typeof lineElement.scrollIntoView === 'function') {
      lineElement.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }, [highlightedLine, selectedFindingIndex]);
  const cancelInFlightRequest = useCallback(() => {
    pendingLive.current?.cancel();
    if (activeRequest.current) {
      activeRequest.current.abort();
      activeRequest.current = null;
    }
    setLoading(false);
    setStreamActive(false);
    setRefreshing(false);
    setError('');
  }, []);

  const handleLanguageChange = (e) => {
    const nextLang = e.target.value;
    cancelInFlightRequest();
    setLanguage(nextLang);
    setExampleId('');
    const availableFrameworks = TEST_FRAMEWORKS[nextLang] || TEST_FRAMEWORKS.python;
    if (!availableFrameworks.some((fw) => fw.value === framework)) {
      setFramework(availableFrameworks[0].value);
    }
    setError('');
  };

  const handleExampleChange = (event) => {
    const example = CODE_EXAMPLES.find((item) => item.id === event.target.value);
    if (!example) return;
    if (code.trim() && !CODE_EXAMPLES.some((item) => item.code === code) &&
      !window.confirm('Replace your edited code with this example?')) return;
    setCode(example.code);
    setExampleId(example.id);
    setError('');
  };

  const handleLoadSample = () => {
    const sample = CODE_EXAMPLES.find((item) => item.language === language) || CODE_EXAMPLES[0];
    if (sample) {
      setCode(sample.code);
      setExampleId(sample.id);
      setError('');
      showToast(`${language.charAt(0).toUpperCase() + language.slice(1)} sample snippet loaded.`);
    }
  };

  const runAnalysis = useCallback(async (
    request,
    controller = new AbortController(),
    { preserveResponse = false, bypassCache = false } = {}
  ) => {
    const { code, language, operation, context, framework } = request;
    if (!code.trim() || code.length > MAX_CODE_LENGTH) {
      cancelInFlightRequest();
      const message = !code.trim()
        ? 'Please paste or load a code snippet before running DevFabric.'
        : 'Code exceeds the 50,000 character limit.';
      setError(message);
      showToast(message, 'error');
      return;
    }
    activeRequest.current?.abort();
    activeRequest.current = controller;
    const current = () => !controller.signal.aborted && activeRequest.current === controller;
    const opConfig = OPERATIONS.find(op => op.id === operation) || OPERATIONS[0];
    setLoading(true);
    setRefreshing(preserveResponse);
    setError('');
    if (!preserveResponse) {
      setResponse(null);
      setResultSnapshot(null);
    }
    setSelectedFindingIndex(null);
    setSeverityFilter('all');
    setCopied(false);
    setCopiedBlockIndex(null);
    setDownloaded(false);
    setActiveJob(null);
    const payload = operation === 'generate-tests'
      ? { code, language, framework, ...(localOnly ? { local_only: true } : {}) }
      : { code, query: operation, context, language, local_only: localOnly };
    const headers = { 'Content-Type': 'application/json', ...(apiKey ? { Authorization: `Bearer ${apiKey}` } : {}) };
    const useStream = streaming && operation === 'explain' && !useBackgroundJob;
    // Credentials are part of the cache key so a changed key cannot reuse another session's response.
    const cacheKey = responseCacheKey(opConfig.endpoint, { ...payload, apiKey });
    const applyResult = (data, saveHistory = true) => {
      if (!current()) return;
      setResultType(operation);
      setAnalyzedCode(code);
      setSubmittedCode(code);
      setResponse(data);
      setResultSnapshot(createResultSnapshot({ ...request, operationLabel: opConfig.label, data }));
      if (saveHistory) {
        const timestamp = new Date().toISOString();
        setHistory(previous => [{
          id: `${timestamp}-${Math.random().toString(36).slice(2)}`,
          timestamp, operation, language, context, code, response: data,
        }, ...previous].slice(0, HISTORY_LIMIT));
      }
    };
    const parseResponse = async (res) => {
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 401) setAuthRequired(true);
        const detail = typeof data.detail === 'string' ? data.detail
          : Array.isArray(data.detail) ? data.detail.map(item => item.msg).join('; ')
          : `Request failed with status ${res.status}`;
        throw new Error(detail);
      }
      return data;
    };
    try {
      if (!useStream && !useBackgroundJob && !bypassCache) {
        const cached = responseCache.get(cacheKey);
        if (cached !== undefined) { applyResult(cached, false); return; }
      }
      setStreamActive(useStream);
      if (useBackgroundJob) {
        let job = await parseResponse(await fetch('/api/jobs/analyze', {
          method: 'POST', headers, body: JSON.stringify({ operation, ...payload }), signal: controller.signal,
        }));
        while (current()) {
          setActiveJob(job);
          if (job.status === 'completed') { applyResult(job.result || {}); return; }
          if (job.status === 'failed' || job.status === 'cancelled') {
            throw new Error(job.error?.message || job.message || 'Background job failed.');
          }
          await new Promise(resolve => {
            const finish = () => { clearTimeout(timer); controller.signal.removeEventListener('abort', finish); resolve(); };
            const timer = setTimeout(finish, 400);
            controller.signal.addEventListener('abort', finish, { once: true });
          });
          if (!current()) return;
          job = await parseResponse(await fetch(`/api/jobs/${job.job_id}`, { headers, signal: controller.signal }));
        }
        return;
      }
      const res = await fetch(useStream ? '/api/ai/explain/stream' : opConfig.endpoint, {
        method: 'POST', headers, body: JSON.stringify(payload), signal: controller.signal,
      });
      if (!current()) return;
      if (res.ok && useStream) {
        let complete = false;
        let partial = '';
        await readEventStream(res, (event, data) => {
          if (!current()) return;
          if (event === 'delta') {
            partial += data.text;
            applyResult({ analysis: partial, suggestions: [], metadata: { provider: 'openai-compatible' } }, false);
          } else if (event === 'result') { complete = true; applyResult(data); }
        });
        if (current() && !complete) throw new Error('Analysis stream ended before completion.');
        return;
      }
      const data = await parseResponse(res);
      if (!current()) return;
      responseCache.set(cacheKey, data);
      applyResult(data);
    } catch (err) {
      if (!current() || err?.name === 'AbortError') return;
      if (useStream) { setResponse(null); setResultSnapshot(null); }
      setError(err.message || 'Unable to reach the DevFabric API. Make sure the backend server is running.');
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null;
        setLoading(false);
        setRefreshing(false);
        setStreamActive(false);
      }
    }
  }, [cancelInFlightRequest, streaming, localOnly, apiKey, useBackgroundJob, responseCache, showToast]);

  useEffect(() => {
    if (!liveAnalysis || !code.trim()) return undefined;
    let controller;
    const schedule = debounce(() => {
      controller = new AbortController();
      runAnalysis({ code, language, operation, context, framework }, controller);
    }, 400);
    pendingLive.current = schedule;
    schedule();
    return () => {
      schedule.cancel();
      controller?.abort();
      if (pendingLive.current === schedule) pendingLive.current = null;
    };
  }, [liveAnalysis, code, language, operation, context, framework, runAnalysis]);

  useEffect(() => () => {
    activeRequest.current?.abort();
    activeRequest.current = null;
  }, []);

  const handleAnalyze = useCallback(() => {
    pendingLive.current?.cancel();
    runAnalysis({ code, language, operation, context, framework });
  }, [code, language, operation, context, framework, runAnalysis]);

  const handleSelectFinding = (index) => {
    setSelectedFindingIndex((prev) => (prev === index ? null : index));
  };

  const handleFindingKeyDown = (e, index) => {
    if (debugDetails.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const nextIndex = (index + 1) % debugDetails.length;
      findingButtonRefs.current[nextIndex]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prevIndex = (index - 1 + debugDetails.length) % debugDetails.length;
      findingButtonRefs.current[prevIndex]?.focus();
    }
  };

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey) ||
        event.altKey || event.shiftKey || event.repeat || event.isComposing ||
        document.querySelector('dialog[open]')) return;
      event.preventDefault();
      if (!loading) handleAnalyze();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleAnalyze, loading]);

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

  const getTestFilename = (lang) => {
    if (lang === 'python') return 'test_generated.py';
    if (lang === 'typescript') return 'generated.test.ts';
    if (lang === 'javascript') return 'generated.test.js';
    return 'generated_tests.txt';
  };

  const handleDownloadTests = () => {
    const text = (response?.tests || []).join('\n\n');
    if (!text) return;
    const blob = new Blob([`${text}\n`], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = getTestFilename(response.language || language);
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleCopy = async () => {
    const text = getCopyText();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(false), 2000);
      showToast('Output copied to clipboard.', 'success');
    } catch {
      setError('Could not copy output to clipboard in this browser context.');
    }
  };

  const handleDownloadMarkdown = () => {
    if (!response) return;
    const activeOpId = resultType || operation;
    const activeOp = OPERATIONS.find((op) => op.id === activeOpId) || selectedOp;
    const activeLang = response.language || resultSnapshot?.language || language;
    const markdown = buildMarkdownReport({
      operation: activeOpId,
      operationLabel: activeOp.label,
      language: activeLang,
      providerLabel,
      context: resultSnapshot?.context ?? context,
      code: resultSnapshot?.code ?? code,
      response,
    });
    const filename = buildReportFilename({
      operation: activeOpId,
      language: activeLang,
    });
    downloadMarkdownFile(filename, markdown);
    setDownloaded(true);
    clearTimeout(downloadTimer.current);
    downloadTimer.current = setTimeout(() => setDownloaded(false), 2000);
  };

  const isOpenAIProvider = response?.metadata?.provider === 'openai-compatible';
  const fallbackDetail = !isOpenAIProvider
    ? formatFallbackDetail(response?.metadata?.provider_error)
    : '';
  const isFallback =
    !isOpenAIProvider && Boolean(response?.metadata?.fallback || fallbackDetail);

  const providerLabel = isOpenAIProvider
    ? `LLM: ${response.metadata.model || 'OpenAI-compatible'}`
    : isFallback
      ? 'Local Static Analyzer (Fallback)'
      : 'Local Static Analyzer';

  const charCount = code.length;
  const lineCount = code ? code.split(/\r\n|[\n\r\u2028\u2029]/).length : 0;
  const isOverLimit = charCount > MAX_CODE_LENGTH;
  const isNearLimit = !isOverLimit && charCount >= MAX_CODE_LENGTH * 0.9;
  const changedFields = getChangedRequestFields(resultSnapshot, { operation, language, code, context });
  const isResultOutdated = changedFields.length > 0;
  const handleClear = () => {
    cancelInFlightRequest();
    setCode(''); setContext(''); setExampleId(''); setResponse(null); setResultSnapshot(null);
    setResultType(null); setSubmittedCode(''); setActiveJob(null);
  };
  const handleCancelJob = async () => {
    const jobId = activeJob?.job_id;
    cancelInFlightRequest();
    setActiveJob(null);
    if (!jobId) return;
    try {
      await fetch(`/api/jobs/${jobId}`, { method: 'DELETE', headers: apiKey ? { Authorization: `Bearer ${apiKey}` } : {} });
    } catch { setError('Unable to cancel the background job on the server.'); }
  };
  const handleCopyBlock = async (text, index) => {
    try {
      await navigator.clipboard.writeText(text);
      clearTimeout(blockCopyTimer.current);
      setCopiedBlockIndex(index);
      blockCopyTimer.current = setTimeout(() => setCopiedBlockIndex(null), 2000);
    } catch { setError('Could not copy output to clipboard in this browser context.'); }
  };
  const severityOptions = ['all', 'error', 'warning', 'info'].map(id => ({
    id, label: id.charAt(0).toUpperCase() + id.slice(1),
    count: id === 'all' ? debugDetails.length : debugDetails.filter(item => item.severity === id).length,
  }));

  return (
    <div className="app">
      <a className="skip-link transition-interactive interactive-link" href="#main-content" onClick={() => document.getElementById('main-content')?.focus()}>Skip to main content</a>
      <MobileNavigation />
      <header className="hero" id="top" tabIndex={-1}>
        <HeroBackdrop />
        <div className="brand-lockup"><BrandMark /><span>DevFabric</span></div>
        <div className="hero-content">
          <h1>DevFabric</h1>
          <p className="subtitle">Open-source tools for understanding code, finding bugs, and generating tests.</p>
        </div>
        <QuickStart />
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
      <main className="container" id="main-content" tabIndex={-1}>
        <FeaturesSection
          onSelect={(id) => {
            setOperation(id);
            const button = document.getElementById(`operation-${id}`);
            button?.focus({ preventScroll: true });
            const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
            button?.scrollIntoView?.({ behavior: reduced ? 'auto' : 'smooth', block: 'center' });
          }}
        />
        <HowItWorks />
        <section className="card shadow-md" id="operations" tabIndex={-1} aria-label="Choose operation">
          <div className="card-header">
            <h2>1. Choose Operation</h2>
          </div>
          <div className="op-grid" role="radiogroup" aria-label="Analysis operation">
            {OPERATIONS.map((op) => (
              <label key={op.id} className={`op-card shadow-sm shadow-interactive transition-interactive hover-lift ${operation === op.id ? 'active' : ''}`}>
                <input className="op-radio transition-interactive" id={`operation-${op.id}`}
                  type="radio" name="operation" value={op.id} checked={operation === op.id}
                  onChange={() => { setOperation(op.id); setError(''); }}
                  aria-labelledby={`operation-${op.id}-title`} aria-describedby={`operation-${op.id}-description`} />
                <span className="op-title" id={`operation-${op.id}-title`}>{op.label}</span>
                <span className="op-desc" id={`operation-${op.id}-description`}>{op.description}</span>
              </label>
            ))}
          </div>
        </section>

        <section className="card shadow-md" id="source-code" tabIndex={-1}>
          <div className="card-header">
            <h2>2. Source Code</h2>
            <div className="controls">
              <select className="transition-interactive"
                aria-label="Programming language"
                value={language}
                onChange={handleLanguageChange}
              >
                <option value="python">Python</option>
                <option value="javascript">JavaScript</option>
                <option value="typescript">TypeScript</option>
                <option value="java">Java</option>
                <option value="cpp">C++</option>
                <option value="go">Go</option>
              </select>
              <select className="transition-interactive"
                aria-label="Code examples"
                value={exampleId}
                onChange={handleExampleChange}
              >
                <option value="" disabled>Code Examples</option>
                {EXAMPLE_CATEGORIES.map((category) => (
                  <optgroup key={category} label={category}>
                    {CODE_EXAMPLES.filter((item) =>
                      item.language === language && item.category === category
                    ).map((item) => (
                      <option key={item.id} value={item.id}>{item.name}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
              {operation === 'generate-tests' && (
                <select className="transition-interactive"
                  aria-label="Test framework"
                  value={framework}
                  onChange={(e) => setFramework(e.target.value)}
                >
                  {(TEST_FRAMEWORKS[language] || TEST_FRAMEWORKS.python).map((fw) => (
                    <option key={fw.value} value={fw.value}>
                      {fw.label}
                    </option>
                  ))}
                </select>
              )}
              <button type="button" className="btn-secondary transition-interactive hover-press" onClick={handleLoadSample}>
                Load Sample
              </button>
              <button type="button" className="btn-secondary transition-interactive hover-press" onClick={handleClear}>Clear</button>
            </div>
          </div>

          <CodeEditor value={code} language={language} invalid={isOverLimit} onChange={value => {
            setCode(value); setExampleId(''); if (error) setError('');
          }} />
          <div className={`editor-meta ${isOverLimit ? 'error' : isNearLimit ? 'warning' : ''}`} aria-live="polite">
            <span>{lineCount} {lineCount === 1 ? 'line' : 'lines'} · {charCount.toLocaleString('en-US')} / 50,000 characters</span>
            {(isOverLimit || isNearLimit) && <span role="status" className="editor-warning">{isOverLimit ? 'Exceeds' : 'Approaching'} 50,000 character limit</span>}
          </div>

          <label className="live-analysis-option">
            <input className="transition-interactive" type="checkbox" checked={liveAnalysis} onChange={e => setLiveAnalysis(e.target.checked)} />
            Live analysis
          </label>
          <p className="live-analysis-note">
            When enabled, code is sent for analysis after you pause typing.
          </p>
          <label className="live-analysis-option">
            <input className="transition-interactive" type="checkbox" checked={streaming} onChange={e => setStreaming(e.target.checked)} />
            Stream explanations
          </label>

          {operation !== 'generate-tests' && (
            <div className="context-row">
              <label htmlFor="context-input">Optional context</label>
              <input className="transition-interactive"
                id="context-input"
                type="text"
                value={context}
                onChange={(e) => setContext(e.target.value)}
                placeholder="e.g., FastAPI route handler, homework helper, performance review..."
              />
            </div>
          )}

          <label className="checkbox-label"><input className="transition-interactive" type="checkbox" checked={localOnly} onChange={e => setLocalOnly(e.target.checked)} />Force local analysis (skip LLM provider)</label>
          {authRequired && <div className="context-row"><label htmlFor="api-key-input">API key (required for this deployment)</label><input className="transition-interactive" id="api-key-input" type="password" autoComplete="off" value={apiKey} onChange={e => handleApiKeyChange(e.target.value)} /></div>}
          <label className="job-toggle"><input className="transition-interactive" type="checkbox" checked={useBackgroundJob} onChange={e => setUseBackgroundJob(e.target.checked)} disabled={loading} />Run as tracked background job</label>
          <div className="action-row">
            <ShortcutTooltip id="analyze-shortcut-tip" text={`Run with ${ANALYZE_SHORTCUT}`}>
              <button
                type="button"
                className="btn-primary transition-interactive hover-press"
                onClick={handleAnalyze}
                aria-label={`Run ${selectedOp.label}`}
                aria-describedby="analyze-shortcut-tip"
                aria-keyshortcuts="Control+Enter Meta+Enter"
              >
                {loading ? 'Analyzing...' : `Run ${selectedOp.label}`}
                {!loading && <ShortcutBadge>{ANALYZE_SHORTCUT}</ShortcutBadge>}
              </button>
            </ShortcutTooltip>
            {loading && <><span role="status">Analyzing...</span><button type="button" className="btn-secondary transition-interactive hover-press" onClick={cancelInFlightRequest}>Cancel</button></>}
          </div>
        </section>

        {activeJob && <section className="card job-status-card" aria-live="polite">
          <h2>Background Job</h2><p>{activeJob.status}: {activeJob.message} ({activeJob.progress}%)</p>
          <div className="progress-track" role="progressbar" aria-label="Background job progress" aria-valuenow={activeJob.progress} aria-valuemin={0} aria-valuemax={100}><div className="progress-fill" style={{ width: `${activeJob.progress}%` }} /></div>
          <p>Job ID: <code>{activeJob.job_id}</code> · Stage: {activeJob.stage}</p>
          {!['completed', 'failed', 'cancelled'].includes(activeJob.status) && <button type="button" className="btn-secondary transition-interactive hover-press" onClick={handleCancelJob}>Cancel Job</button>}
        </section>}
        {error && (
          <div className="alert-error" role="alert">
            <strong>Error:</strong> {error}
          </div>
        )}

        {streamActive && (
          <button type="button" className="btn-secondary transition-interactive hover-press" onClick={() => {
            activeRequest.current?.abort();
            activeRequest.current = null;
            setLoading(false);
            setStreamActive(false);
            setResponse(null);
          }}>Cancel stream</button>
        )}
        {loading && !response && (
          <section
            className="card response skeleton-card"
            aria-busy="true"
            aria-label="Loading analysis result"
          >
            <div className="card-header">
              <div className="response-title">
                <div className="skeleton skeleton-title" />
                <div className="skeleton skeleton-badge" />
              </div>
              <div className="skeleton skeleton-btn" />
            </div>
            <div className="skeleton-body">
              <div className="skeleton skeleton-line skeleton-line-full" />
              <div className="skeleton skeleton-line skeleton-line-long" />
              <div className="skeleton skeleton-line skeleton-line-medium" />
              <div className="skeleton skeleton-line skeleton-line-short" />
            </div>
          </section>
        )}

        {response && (
          <>
          <section className="card response shadow-md" aria-live="polite" data-result-operation={resultType}>
            <PullToRefresh refreshing={refreshing} disabled={loading} onRefresh={() => runAnalysis({ code, language, operation, context, framework }, undefined, { preserveResponse: true, bypassCache: true })}>
            <div className="card-header">
              <div className="response-title">
                <h2>Result</h2>
                <span className="origin-badge">{resultSnapshot?.operationLabel} · {resultSnapshot?.languageLabel}</span>
                {isResultOutdated && <span className="stale-badge">Outdated</span>}
                <span
                  className={`provider-badge ${isFallback ? 'provider-badge-fallback' : ''}`}
                >
                  {providerLabel}
                </span>
              </div>
              <div className="response-actions">
                <button type="button" className="btn-secondary transition-interactive hover-press" onClick={() => { setResponse(null); setResultSnapshot(null); }}>Clear Result</button>
                {resultType === 'generate-tests' && (response.tests || []).length > 0 && (
                  <button
                    type="button"
                    className="btn-secondary transition-interactive hover-press"
                    onClick={handleDownloadTests}
                  >
                    Download Tests
                  </button>
                )}
                <button type="button" className="btn-secondary transition-interactive hover-press" onClick={handleCopy}>
                  {copied ? 'Copied!' : 'Copy Output'}
                </button>
                <button
                  type="button"
                  className="btn-secondary transition-interactive hover-press"
                  onClick={handleDownloadMarkdown}
                >
                  {downloaded ? 'Downloaded!' : 'Download Markdown'}
                </button>
              </div>
            </div>

            {isResultOutdated && <div className="alert-outdated" role="status">Showing previous <strong>{resultSnapshot.operationLabel}</strong> ({resultSnapshot.languageLabel}) result. Changed since last run: {formatChangedFields(changedFields)}. Run <strong>{selectedOp.label}</strong> to update.</div>}
            {isFallback && (
              <div className="fallback-notice" role="status">
                <strong>Provider fallback:</strong>{' '}
                {fallbackDetail ||
                  'Configured provider was not used; fell back to local static analysis.'}
              </div>
            )}

            {resultType === 'explain' && (
              <>
                <pre className="output-block">{response.analysis}</pre>
                <ResultsComparison before={analyzedCode} after={response.revised_code} />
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
                  <div className="test-block" key={index}><button type="button" className="btn-copy-block transition-interactive" aria-label={`Copy test block ${index + 1}`} onClick={() => handleCopyBlock(testCode, index)}>{copiedBlockIndex === index ? 'Copied' : 'Copy'}</button><pre className="output-block">{testCode}</pre></div>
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
                  <>
                  <div className="filter-pills" role="group" aria-label="Filter issues by severity">{severityOptions.map(option => <button type="button" key={option.id} className={`filter-pill ${severityFilter === option.id ? 'active' : ''} transition-interactive`} aria-pressed={severityFilter === option.id} onClick={() => setSeverityFilter(option.id)}>{option.label} <span>{option.count}</span></button>)}</div>
                  <div className="debug-layout">
                    <div className="issue-list" role="group" aria-label="Debug findings">
                      {debugDetails.map((item, index) => {
                        const isSelected = selectedFindingIndex === index;
                        const validLine = resolveValidLineNumber(
                          item?.line,
                          submittedLines.length
                        );
                        const severity = item?.severity || 'info';

                        return (
                          <button
                            key={index}
                            hidden={severityFilter !== 'all' && item.severity !== severityFilter}
                            type="button"
                            ref={(el) => {
                              findingButtonRefs.current[index] = el;
                            }}
                            className={`issue-item shadow-sm severity-${severity}${
                              isSelected ? ' is-selected' : ''
                            } transition-interactive`}
                            onClick={() => handleSelectFinding(index)}
                            onKeyDown={(e) => handleFindingKeyDown(e, index)}
                            aria-pressed={isSelected}
                          >
                            <div className="issue-meta">
                              <span className="severity-pill">
                                {severity.toUpperCase()}
                              </span>
                              {hasReportedLine(item?.line) && (
                                <span className="line-pill">Line {item.line}</span>
                              )}
                              {isSelected && validLine === null && (
                                <span className="line-status-pill">
                                  Line unavailable in source
                                </span>
                              )}
                            </div>
                            <p className="issue-message">{item.message}</p>
                            {item.suggestion && (
                              <p className="issue-suggestion">
                                Fix: {item.suggestion}
                              </p>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    {submittedLines.length > 0 && (
                      <div className="submitted-source-panel">
                        <div className="submitted-source-header">
                          <h3>Submitted Source</h3>
                          {highlightedLine !== null ? (
                            <span className="source-status-badge active">
                              Highlighting Line {highlightedLine}
                            </span>
                          ) : selectedFinding ? (
                            <span className="source-status-badge unavailable">
                              No matching line in submitted source
                            </span>
                          ) : (
                            <span className="source-status-badge">
                              Select a finding to highlight its line
                            </span>
                          )}
                        </div>
                        <div
                          className="submitted-source-code"
                          role="region"
                          aria-label="Submitted source code"
                        >
                          {submittedLines.map((lineText, idx) => {
                            const lineNumber = idx + 1;
                            const isHighlighted = highlightedLine === lineNumber;
                            const hasFinding = reportedLineSet.has(lineNumber);

                            return (
                              <div
                                key={lineNumber}
                                ref={(el) => {
                                  if (el) {
                                    sourceLineRefs.current[lineNumber] = el;
                                  } else {
                                    delete sourceLineRefs.current[lineNumber];
                                  }
                                }}
                                data-line-number={lineNumber}
                                data-highlighted={isHighlighted ? 'true' : 'false'}
                                aria-current={isHighlighted ? 'true' : undefined}
                                className={`source-line${
                                  hasFinding ? ' has-finding' : ''
                                }${
                                  isHighlighted
                                    ? ` is-highlighted severity-${
                                        selectedFinding?.severity || 'info'
                                      }`
                                    : ''
                                }`}
                              >
                                <span
                                  className="source-line-number"
                                  aria-hidden="true"
                                >
                                  {lineNumber}
                                </span>
                                <code className="source-line-text">
                                  {lineText.length > 0 ? lineText : ' '}
                                </code>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                  </>
                )}
              </>
            )}
            <AnalysisVisualizations code={submittedCode} language={resultSnapshot?.language || language} response={response} />
            </PullToRefresh>
          </section>
          </>
        )}
        <TryItNow />
      </main>
      </div>

      <footer className="footer" id="footer" tabIndex={-1}>
        <div className="footer-inner">
          <div className="footer-brand">
            <a className="footer-logo brand-lockup transition-interactive interactive-link" href="#top">
              <BrandMark /><span>DevFabric</span>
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
                    <a className="transition-interactive"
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
                  <a className="transition-interactive"
                    href="https://github.com/deepikagandla7456/devfabric"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    GitHub repository
                  </a>
                </li>
                <li>
                  <a className="transition-interactive"
                    href="https://github.com/deepikagandla7456/devfabric/blob/main/CONTRIBUTING.md"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Contributing Guide
                  </a>
                </li>
                <li>
                  <a className="transition-interactive"
                    href="https://github.com/deepikagandla7456/devfabric/issues"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    GitHub Issues
                  </a>
                </li>
              </ul>
            </div>

            <div className="footer-column">
              <h2>Resources</h2>
              <ul>
                <li>
                  <a className="transition-interactive interactive-link" href="/docs" target="_blank" rel="noopener noreferrer">
                    API Docs
                  </a>
                </li>
                <li>
                  <a className="transition-interactive interactive-link" href="/api/health" target="_blank" rel="noopener noreferrer">
                    API Health
                  </a>
                </li>
                <li>
                  <a className="transition-interactive"
                    href="https://github.com/deepikagandla7456/devfabric/blob/main/LICENSE"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    MIT License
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
