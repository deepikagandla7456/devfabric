import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './App.css';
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
import { ToastContainer } from './components/Toast';
import PullToRefresh from './components/PullToRefresh';
import MobileNavigation from './MobileNavigation';
import './SkipLink.css';
import { createResponseCache, responseCacheKey } from './responseCache';
import {
  createResultSnapshot,
  formatChangedFields,
  getChangedRequestFields,
} from './resultState';
import BrandMark from './BrandMark';
import HeroBackdrop from './HeroBackdrop';
import './interactions.css';
import './scrollbars.css';
import FeaturesSection from './FeaturesSection';
import HowItWorks from './HowItWorks';
import TryItNow from './TryItNow';
import QuickStart from './QuickStart';
import ResultsComparison from './ResultsComparison';
import KeyboardShortcuts, { ANALYZE_SHORTCUT, ShortcutBadge, ShortcutTooltip } from './KeyboardShortcuts';

import { CODE_EXAMPLES, EXAMPLE_CATEGORIES } from './codeExamples';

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

};


const ResultsPanel = lazy(() => import('./ResultsPanel'));

class ResultsBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return <p className="card" role="alert">Unable to render results panel.</p>;
    }
    return this.props.children;
  }
}

const MAX_CODE_LENGTH = 50000;
const CODE_LENGTH_WARNING_THRESHOLD = 0.9;

const OPERATIONS = [
  {
    id: 'explain',
    label: 'Explain Code',
    description: 'Walk through how it works and get cleanup ideas',
    endpoint: '/api/ai/explain',
  },
  {
    id: 'generate-tests',
    label: 'Generate Tests',
    description: 'Draft unit tests and edge cases for your functions',
    endpoint: '/api/ai/generate-tests',
  },
  {
    id: 'debug',
    label: 'Find Bugs',
    description: 'Spot syntax errors, common mistakes, and risky patterns',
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
  const [responseCache] = useState(() => createResponseCache());
  const [code, setCode] = useState(CODE_EXAMPLES[0].code);
  const [language, setLanguage] = useState('python');
  const [exampleId, setExampleId] = useState('');
  const [submittedCode, setSubmittedCode] = useState('');
  const [framework, setFramework] = useState('pytest');
  const [operation, setOperation] = useState('explain');
  const [context, setContext] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyTimeoutRef = useRef(null);

  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) {
        clearTimeout(copyTimeoutRef.current);
      }
    };
  }, []);

  const resetCopied = () => {
    if (copyTimeoutRef.current) {
      clearTimeout(copyTimeoutRef.current);
      copyTimeoutRef.current = null;
    }
    setCopied(false);
  };
  const [localOnly, setLocalOnly] = useState(false);
  const [response, setResponse] = useState(null);
  const [analyzedCode, setAnalyzedCode] = useState('');
  const [resultType, setResultType] = useState(null);
  const [resultSnapshot, setResultSnapshot] = useState(null);
  const [selectedFindingIndex, setSelectedFindingIndex] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [toasts, setToasts] = useState([]);
  const nextToastId = useRef(1);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id));
  }, []);

  const showToast = useCallback((message, type = 'info', duration = 2500) => {
    const id = nextToastId.current++;
    setToasts((prev) => [...prev.slice(-3), { id, message, type, duration }]);
  }, []);
  const [copiedBlockIndex, setCopiedBlockIndex] = useState(null);
  const copyBlockTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (copyBlockTimerRef.current) {
        clearTimeout(copyBlockTimerRef.current);
      }
    };
  }, []);
  const sampleRequest = useRef(0);
  const [useBackgroundJob, setUseBackgroundJob] = useState(false);
  const [activeJob, setActiveJob] = useState(null);
  const pollTimerRef = useRef(null);

  const stopPolling = () => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  useEffect(() => () => stopPolling(), []);
  const [authRequired, setAuthRequired] = useState(false);
  const [apiKey, setApiKey] = useState(() => {
    try {
      return window.sessionStorage.getItem('devfabric_api_key') || '';
    } catch {
      return '';
    }
  });

  useEffect(() => {
    let active = true;
    Promise.resolve()
      .then(() => fetch('/api/health'))
      .then((res) => (res && res.ok ? res.json() : null))
      .then((data) => {
        if (active && data && typeof data.auth_required === 'boolean') {
          setAuthRequired(data.auth_required);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const handleApiKeyChange = (value) => {
    setApiKey(value);
    try {
      if (value) {
        window.sessionStorage.setItem('devfabric_api_key', value);
      } else {
        window.sessionStorage.removeItem('devfabric_api_key');
      }
    } catch {
      // Ignore storage errors in restricted browser contexts.
    }
  };

  const [availableModels, setAvailableModels] = useState([]);
  const [defaultModel, setDefaultModel] = useState('');
  const [llmConfigured, setLlmConfigured] = useState(false);
  const [selectedModel, setSelectedModel] = useState(() => {
    try {
      return window.sessionStorage.getItem('devfabric_model') || '';
    } catch {
      return '';
    }
  });

  useEffect(() => {
    let active = true;
    const headers = { Accept: 'application/json' };
    if (apiKey.trim()) {
      headers.Authorization = `Bearer ${apiKey.trim()}`;
    }
    Promise.resolve()
      .then(() => fetch('/api/ai/models', { headers }))
      .then((res) => (res && res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data) return;
        const models = Array.isArray(data.models) ? data.models.filter((m) => typeof m === 'string') : [];
        setAvailableModels(models);
        setDefaultModel(typeof data.default_model === 'string' ? data.default_model : '');
        setLlmConfigured(Boolean(data.llm_configured));
        setSelectedModel((prev) =>
          prev && models.includes(prev) ? prev : data.default_model || models[0] || ''
        );
      })
      .catch(() => {
        if (active) {
          setAvailableModels([]);
          setLlmConfigured(false);
        }
      });
    return () => {
      active = false;
    };
  }, [apiKey]);

  const handleModelChange = (event) => {
    const value = event.target.value;
    setSelectedModel(value);
    try {
      if (value) {
        window.sessionStorage.setItem('devfabric_model', value);
      } else {
        window.sessionStorage.removeItem('devfabric_model');
      }
    } catch {
      // Ignore storage errors in restricted browser contexts.
    }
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
    setError('');
    setCopied(false);
  };
  const [downloaded, setDownloaded] = useState(false);
  const [liveAnalysis, setLiveAnalysis] = useState(false);
  const [severityFilter, setSeverityFilter] = useState('all');
  const [streaming, setStreaming] = useState(false);
  const [streamActive, setStreamActive] = useState(false);
  const activeRequest = useRef(null);
  const pendingLive = useRef(null);

  const sourceLineRefs = useRef({});
  const findingButtonRefs = useRef([]);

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
  const changedFields = getChangedRequestFields(result, {
    operation,
    language,
    code,
    context,
  });
  const isResultOutdated = changedFields.length > 0;

  const handleOperationChange = (nextOperation) => {
    setOperation(nextOperation);
    setError('');
  };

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
    setError('');
  }, []);

  const handleLanguageChange = (e) => {
    sampleRequest.current += 1;
    const nextLang = e.target.value;
    cancelInFlightRequest();
    setLanguage(nextLang);
    setExampleId('');
    const availableFrameworks = TEST_FRAMEWORKS[nextLang] || TEST_FRAMEWORKS.python;
    if (!availableFrameworks.some((fw) => fw.value === framework)) {
      setFramework(availableFrameworks[0].value);
    }
    setResponse(null);
    setResultSnapshot(null);
    setSubmittedCode('');
    setSelectedFindingIndex(null);
    setError('');
    setCopiedBlockIndex(null);
  };

  const handleCodeChange = (e) => {
    setCode(e.target.value);
    if (error) {
      setError('');
    }
  };

  const handleContextChange = (e) => {
    setContext(e.target.value);
  };

  const parseErrorMessage = (data, status) => {
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg).join('; ');
    return `Request failed with status ${status}`;
  };

  const pollJobStatus = async (jobId, opId) => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(parseErrorMessage(data, res.status));
      }

      setActiveJob(data);

      if (data.status === 'completed') {
        setResultType(opId);
        setResponse(data.result || {});
        setLoading(false);
        stopPolling();
        return;
      }

      if (data.status === 'failed') {
        setError(data.error?.message || data.message || 'Background job failed.');
        setLoading(false);
        stopPolling();
        return;
      }

      pollTimerRef.current = setTimeout(() => pollJobStatus(jobId, opId), 400);
    } catch (err) {
      setError(err?.message || 'Failed to poll background job status.');
      setLoading(false);
      stopPolling();
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob?.job_id) return;
    stopPolling();
    try {
      await fetch(`/api/jobs/${activeJob.job_id}`, { method: 'DELETE' });
    } catch {
      // Ignore network errors when cancelling
    }
    setActiveJob(null);
    setLoading(false);
  };

  const handleClearResult = () => {
    setResult(null);
    resetCopied();
  };

  const handleExampleChange = (event) => {
    const example = CODE_EXAMPLES.find((item) => item.id === event.target.value);
    if (!example) return;
    if (code.trim() && !CODE_EXAMPLES.some((item) => item.code === code) &&
      !window.confirm('Replace your edited code with this example?')) return;
    setCode(example.code);
    setExampleId(example.id);
    setResponse(null);
    setError('');
    setSeverityFilter('all');
  };

  const handleLoadSample = () => {
    const sample = CODE_EXAMPLES.find((item) => item.language === language) || CODE_EXAMPLES[0];
    if (sample) {
      setCode(sample.code);
      setExampleId(sample.id);
      setError('');
    }
  };

  const handleClear = () => {
    pendingLive.current?.cancel();
    pendingLive.current = null;
    activeRequest.current?.abort();
    activeRequest.current = null;
    setLoading(false);
    setStreamActive(false);
    setCode('');
    setContext('');
    setResponse(null);
    setResultType(null);
    setError('');
    setCopied(false);
  };

  const handleAnalyze = useCallback(async ({ preserveResponse = false } = {}) => {
    if (!code.trim()) {
      const msg = 'Please paste or load a code snippet before running DevFabric.';
      setError(msg);
      showToast(msg, 'error');
      return;
    }

    pendingLive.current?.cancel();
    pendingLive.current = null;
    cancelInFlightRequest();
    stopPolling();

    const controller = new AbortController();
    activeRequest.current = controller;
    const opConfig = OPERATIONS.find((op) => op.id === operation) || OPERATIONS[0];
    const requestSnapshot = {
      operation: selectedOp.id,
      operationLabel: selectedOp.label,
      language,
      code,
      context,
      model: selectedModel,
    };

    if (preserveResponse) {
      setRefreshing(true);
    } else {
      setLoading(true);
      setResponse(null);
    }
    setError('');
    setActiveJob(null);
    setResult(null);
    resetCopied();
    setResultSnapshot(null);
    setSelectedFindingIndex(null);
    sourceLineRefs.current = {};
    findingButtonRefs.current = [];
    setSeverityFilter('all');
    setCopiedBlockIndex(null);
    if (copyBlockTimerRef.current) {
      clearTimeout(copyBlockTimerRef.current);
      copyBlockTimerRef.current = null;
    }
    setDownloaded(false);

    const payload =
      operation === 'generate-tests'
        ? {
            code,
            language,
            framework,
            local_only: localOnly,
            ...(selectedModel ? { model: selectedModel } : {}),
          }
        : {
            code,
            query: operation,
            context,
            language,
            local_only: localOnly,
            ...(selectedModel ? { model: selectedModel } : {}),
          };

    const cacheKey = responseCacheKey(selectedOp.endpoint, payload);
    try {
      const cached = responseCache.get(cacheKey);
      if (cached !== undefined) {
        setResultType(operation);
        setResponse(cached);
        return;
      }

      if (useBackgroundJob) {
        const jobHeaders = { 'Content-Type': 'application/json' };
        if (apiKey.trim()) {
          jobHeaders.Authorization = `Bearer ${apiKey.trim()}`;
        }
        const res = await fetch('/api/jobs/analyze', {
          method: 'POST',
          headers: jobHeaders,
          body: JSON.stringify({
            operation,
            ...payload,
          }),
          signal: controller.signal,
        });
        const job = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(parseErrorMessage(job, res.status));
        }
        setActiveJob(job);
        if (job.status === 'completed') {
          setResultType(operation);
          setResponse(job.result || {});
          return;
        }
        if (job.status === 'failed') {
          throw new Error(job.error?.message || job.message || 'Background job failed.');
        }
        pollTimerRef.current = setTimeout(() => pollJobStatus(job.job_id, operation), 300);
        return;
      }

      const headers = { 'Content-Type': 'application/json' };
      if (apiKey.trim()) {
        headers.Authorization = `Bearer ${apiKey.trim()}`;
      }

      const useStream = Boolean(streaming);
      setStreamActive(useStream);
      const streamEndpoints = {
        explain: '/api/ai/explain/stream',
        debug: '/api/ai/debug/stream',
        'generate-tests': '/api/ai/generate-tests/stream',
      };
      const targetEndpoint = useStream
        ? streamEndpoints[operation] || opConfig.endpoint
        : opConfig.endpoint;
      const res = await fetch(targetEndpoint, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      if (controller.signal.aborted || activeRequest.current !== controller) {
        return;
      }

      if (res.ok && useStream) {
        let complete = false;
        let partial = '';
        let finalResult = null;
        const streamedFindings = [];
        const streamedTests = [];
        await readEventStream(res, (event, data) => {
          if (controller.signal.aborted || activeRequest.current !== controller) return;
          if (event === 'delta') {
            partial += data.text;
            setResultType('explain');
            setResponse({ analysis: partial, suggestions: [], metadata: { provider: 'streaming' } });
          } else if (event === 'finding') {
            streamedFindings.push(data);
            setResultType('debug');
            setResponse({
              issues: streamedFindings.map((item) => `[${String(item.severity || 'info').toUpperCase()}] ${item.message}`),
              details: [...streamedFindings],
              count: streamedFindings.length,
              metadata: { provider: 'streaming' },
            });
          } else if (event === 'test') {
            streamedTests.push(data.code);
            setResultType('generate-tests');
            setResponse({
              tests: [...streamedTests],
              count: streamedTests.length,
              language,
              framework,
              metadata: { provider: 'streaming' },
            });
          } else if (event === 'result') {
            complete = true;
            finalResult = data;
            setResultType(operation);
            setResponse(data);
          }
        });
        if (controller.signal.aborted || activeRequest.current !== controller) {
          return;
        }
        if (!complete) throw new Error('Analysis stream ended before completion.');
        if (finalResult) {
          setResult(createResultSnapshot({ ...requestSnapshot, data: finalResult }));
          setAnalyzedCode(code);
          setSubmittedCode(code);
          setResultSnapshot({ code, context, language });
        }
        return;
      }

      const data = await res.json().catch(() => ({}));

      if (controller.signal.aborted || activeRequest.current !== controller) {
        return;
      }

      if (!res.ok) {
        if (res.status === 401) {
          setAuthRequired(true);
        }
        throw new Error(parseErrorMessage(data, res.status));
      }

      if (!data || typeof data !== 'object') {
        throw new Error('The API returned an invalid response.');
      }

      responseCache.set(cacheKey, data);
      setResult(createResultSnapshot({ ...requestSnapshot, data }));
      setResultType(operation);
      setAnalyzedCode(code);
      setResponse(data);
      setSubmittedCode(code);
      setResultSnapshot({ code, context, language });
      const timestamp = new Date().toISOString();
      const entry = {
        id: `${timestamp}-${Math.random().toString(36).slice(2)}`,
        timestamp, operation, language, context, code, response: data,
      };
      setHistory((previous) => [entry, ...previous].slice(0, HISTORY_LIMIT));
    } catch (err) {
      if (
        err?.name === 'AbortError' ||
        controller.signal.aborted ||
        activeRequest.current !== controller
      ) {
        return;
      }
      const msg =
        err.message ||
        'Unable to reach the DevFabric API. Make sure the backend server is running.';
      setError(msg);
      showToast(msg, 'error');
      setResponse(null);
      setResult(null);
      setResultSnapshot(null);
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null;
      }
      if (preserveResponse) {
        setRefreshing(false);
      } else {
        setLoading(false);
      }
      setStreamActive(false);
    }
  }, [code, language, operation, context, framework, localOnly, selectedModel, useBackgroundJob, streaming, apiKey, responseCache]);

// Cancel active requests when the component unmounts
useEffect(() => () => {
  activeRequest.current?.abort();
  activeRequest.current = null;
}, []);

// Keyboard shortcut: Ctrl + Enter / Cmd + Enter
useEffect(() => {
    if (!liveAnalysis || !code.trim()) return undefined;
    const schedule = debounce(() => {
      handleAnalyze();
    }, 400);
    pendingLive.current = schedule;
    schedule();
    return () => {
      schedule.cancel();
      if (pendingLive.current === schedule) pendingLive.current = null;
    };
  }, [liveAnalysis, code, language, operation, context, framework, handleAnalyze]);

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
    if (!result?.data) return '';
    if (result.operation === 'explain') {
      return result.data.analysis || '';
    }
    if (result.operation === 'generate-tests') {
      return (result.data.tests || []).join('\n\n');
    }
    return (result.data.issues || []).join('\n');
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
      resetCopied();
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
      showToast('Output copied to clipboard.', 'success');
      copyTimeoutRef.current = setTimeout(() => {
        setCopied(false);
        copyTimeoutRef.current = null;
      }, 2000);
    } catch {
      setError("Couldn't copy to your clipboard. Try selecting the text manually.");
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
      const msg = 'Could not copy output to clipboard in this browser context.';
      setError(msg);
      showToast(msg, 'error');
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
    setTimeout(() => setDownloaded(false), 2000);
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

  const severityCounts = debugDetails.reduce(
    (acc, item) => {
      const level = (item.severity || '').toLowerCase();
      if (level in acc) acc[level] += 1;
      return acc;
    },
    { error: 0, warning: 0, info: 0 }
  );
  const filteredDebugDetails =
    severityFilter === 'all'
      ? debugDetails
      : debugDetails.filter((item) => (item.severity || '').toLowerCase() === severityFilter);
  const severityOptions = [
    { id: 'all', label: 'All', count: debugDetails.length },
    { id: 'error', label: 'Error', count: severityCounts.error },
    { id: 'warning', label: 'Warning', count: severityCounts.warning },
    { id: 'info', label: 'Info', count: severityCounts.info },
  ];

  return (
    <div className="app">
      <MobileNavigation />
      <a
        className="skip-link"
        href="#main-content"
        onClick={() => document.getElementById('main-content')?.focus()}
      >
        Skip to main content
      </a>
      <header className="hero" id="top">
        <h1 className="brand-lockup"><BrandMark /> <span>DevFabric</span></h1>
        <HeroBackdrop />
        <div className="hero-content">
          <h1>DevFabric</h1>
          <p className="subtitle">
            Open-source AI-powered Developer Experience Platform for code understanding,
            debugging, automated test generation, and code quality checks.
          </p>
        </div>
        <picture className="hero-mark">
          <source
            type="image/webp"
            srcSet={`${process.env.PUBLIC_URL || ''}/images/devfabric-mark-96.webp 96w, ${process.env.PUBLIC_URL || ''}/images/devfabric-mark-192.webp 192w`}
            sizes="48px"
          />
          <img
            src={`${process.env.PUBLIC_URL || ''}/images/devfabric-mark-96.png`}
            srcSet={`${process.env.PUBLIC_URL || ''}/images/devfabric-mark-96.png 96w, ${process.env.PUBLIC_URL || ''}/images/devfabric-mark-192.png 192w`}
            sizes="48px"
            width="48"
            height="48"
            alt=""
            decoding="async"
          />
        </picture>
        <h1>DevFabric</h1>
        <p className="subtitle">
          Paste a snippet to see how it works, catch bugs early, or draft unit tests.
        </p>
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
            <h2 id="operations-heading">1. Choose Operation</h2>
          </div>
          <div className="op-grid" role="radiogroup" aria-label="Analysis operation">
            {OPERATIONS.map((op) => (
              <label key={op.id} className={`op-card ${operation === op.id ? 'active' : ''}`}>
                <input
                  className="op-radio"
                  type="radio"
                  name="operation"
                  value={op.id}
                  checked={operation === op.id}
                  onChange={() => setOperation(op.id)}
                  aria-labelledby={`operation-${op.id}-title`}
                  aria-describedby={`operation-${op.id}-description`}
                />
                <span className="op-title" id={`operation-${op.id}-title`}>{op.label}</span>
                <span className="op-desc" id={`operation-${op.id}-description`}>{op.description}</span>
              </label>
            ))}
          </div>
        </section>

        <section className="card shadow-md" id="source-code" tabIndex={-1} aria-labelledby="source-heading">
          <div className="card-header">
            <h2>2. Add your code</h2>
            <h2 id="source-heading">2. Source Code</h2>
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
                <option value="java">Java</option>
                <option value="cpp">C++</option>
                <option value="go">Go</option>
              </select>
              <select
                aria-label="AI model"
                value={selectedModel}
                onChange={handleModelChange}
                disabled={localOnly}
              >
                {availableModels.length === 0 ? (
                  <option value="">Local analyzer / server default</option>
                ) : (
                  availableModels.map((modelName) => (
                    <option key={modelName} value={modelName}>
                      {modelName === defaultModel ? `${modelName} (default)` : modelName}
                    </option>
                  ))
                )}
              </select>
              <select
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
                <select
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
              <button type="button" className="btn-secondary" onClick={handleLoadSample}>
                Load sample
              </button>
              <button type="button" className="btn-secondary" onClick={handleClear}>
                Clear
              </button>
            </div>
          </div>

          <textarea
            className={`transition-interactive${isOverLimit ? ' input-error' : ''}`}
            aria-label="Code to analyze"
            value={code}
            onChange={(e) => { setCode(e.target.value); setExampleId(''); }}
            placeholder="Paste your source code here..."
            rows={12}
            spellCheck={false}
          />

          <div className={`editor-meta ${limitStatusClass}`.trim()} aria-live="polite">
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
            <input type="checkbox" checked={liveAnalysis} onChange={e => setLiveAnalysis(e.target.checked)} />
            Live analysis
          </label>
          <p className="live-analysis-note">
            When enabled, code is sent for analysis after you pause typing.
          </p>
          <label className="live-analysis-option">
            <input type="checkbox" checked={streaming} onChange={e => setStreaming(e.target.checked)} />
            Stream results in real time
          </label>

          {operation !== 'generate-tests' && (
            <div className="context-row">
              <label htmlFor="context-input">Extra context (optional)</label>
              <input
                className="transition-interactive"
                id="context-input"
                type="text"
                value={context}
                onChange={handleContextChange}
                placeholder="e.g., FastAPI route handler, homework helper, performance review..."
              />
            </div>
          )}

          <div className="context-row">
            <label htmlFor="local-only-input" className="checkbox-label">
              <input
                id="local-only-input"
                type="checkbox"
                checked={localOnly}
                onChange={(e) => setLocalOnly(e.target.checked)}
              />
              <span>Force local analysis (skip LLM provider)</span>
            </label>
          </div>
          {authRequired && (
            <div className="context-row">
              <label htmlFor="api-key-input">API key (required for this deployment)</label>
              <input
                id="api-key-input"
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => handleApiKeyChange(e.target.value)}
                placeholder="Enter Bearer / X-API-Key token..."
              />
            </div>
          )}

          <div className="action-row">
            <label className="job-toggle">
              <input
                type="checkbox"
                checked={useBackgroundJob}
                onChange={(e) => setUseBackgroundJob(e.target.checked)}
                disabled={loading}
              />
              <span>Run as tracked background job</span>
            </label>
            <ShortcutTooltip id="analyze-shortcut-tip" text={`Run with ${ANALYZE_SHORTCUT}`}>
              <button
                type="button"
                className="btn-primary"
                onClick={handleAnalyze}
                disabled={loading}
                aria-describedby="analyze-shortcut-tip"
                aria-keyshortcuts="Control+Enter Meta+Enter"
              >
                {loading ? 'Analyzing...' : `Run ${selectedOp.label}`}
                {!loading && <ShortcutBadge>{ANALYZE_SHORTCUT}</ShortcutBadge>}
              </button>
            </ShortcutTooltip>
          </div>
        </section>

        {activeJob && (
          <section className="card job-status-card" aria-live="polite">
            <div className="card-header">
              <div className="response-title">
                <h2>Background Job</h2>
                <span className={`job-badge status-${activeJob.status}`}>
                  {activeJob.status.toUpperCase()}
                </span>
              </div>
              {!['completed', 'failed'].includes(activeJob.status) && (
                <button type="button" className="btn-secondary" onClick={handleCancelJob}>
                  Cancel Job
                </button>
              )}
            </div>
            <p className="job-message">
              {activeJob.message} ({activeJob.progress}%)
            </p>
            <div className="progress-track" role="progressbar" aria-valuenow={activeJob.progress} aria-valuemin={0} aria-valuemax={100}>
              <div className="progress-fill" style={{ width: `${activeJob.progress}%` }} />
            </div>
            <p className="job-meta">
              Job ID: <code>{activeJob.job_id}</code> · Stage: <code>{activeJob.stage}</code>
            </p>
          </section>
        )}

        {error && (
          <div className="alert-error" role="alert">
            <strong>Error:</strong> {error}
          </div>
        )}

        <span className="sr-only" role="status">
          {copied ? 'Output copied to clipboard.' : loading ? 'Analyzing.' : response ? 'Analysis complete.' : ''}
        </span>

        {streamActive && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              activeRequest.current?.abort();
              activeRequest.current = null;
              setLoading(false);
              setStreamActive(false);
              setResponse(null);
            }}
          >
            Cancel stream
          </button>
        )}

        {loading && !result && (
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

        {result && (
          <section
            className={`card response ${isResultOutdated ? 'is-outdated' : ''}`}
            aria-live="polite"
            data-result-operation={result.operation}
          >
            <div className="card-header">
              <div className="response-title">
                <h2>Result</h2>
                <span className="origin-badge">
                  {result.operationLabel} &middot; {result.languageLabel}
                </span>
                <span className="provider-badge">{providerLabel}</span>
                {isResultOutdated && (
                  <span className="stale-badge">Outdated</span>
                )}
              </div>
              <div className="controls">
                <button type="button" className="btn-secondary" onClick={handleCopy}>
                  {copied ? 'Copied!' : 'Copy Output'}
                </button>
                <button type="button" className="btn-secondary" onClick={handleDownloadMarkdown}>
                  {downloaded ? 'Downloaded!' : 'Download Markdown'}
                </button>
                <button type="button" className="btn-secondary" onClick={handleClearResult}>
                  Clear Result
                </button>
              </div>
            </div>

            {isResultOutdated && (
              <div className="alert-outdated" role="status">
                Showing previous <strong>{result.operationLabel}</strong> ({result.languageLabel})
                result. Changed since last run: {formatChangedFields(changedFields)}. Run{' '}
                <strong>{selectedOp.label}</strong> to update.
              </div>
            )}

            {result.operation === 'explain' && (
              <>
                <pre className="output-block">{result.data.analysis}</pre>
                {Array.isArray(result.data.suggestions) && result.data.suggestions.length > 0 && (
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

            {result.operation === 'generate-tests' && (
              <>
                <p className="result-meta">
                  Generated <strong>{result.data.count}</strong> {result.data.framework} test block(s)
                  for {result.data.language}.
                </p>
                {(result.data.tests || []).map((testCode, index) => (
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
                {(result.data.tests || []).length > 0 && (
                  <button type="button" className="btn-secondary" onClick={handleDownloadTests}>
                    Download Tests
                  </button>
                )}
              </>
            )}

            {result.operation === 'debug' && (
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

      <footer className="footer" id="footer" tabIndex={-1}>
        <div className="footer-inner">
          <div className="footer-brand">
            <a className="footer-logo brand-lockup" href="#top">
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
                      onClick={() => handleOperationChange(op.id)}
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
                    GitHub
                  </a>
                </li>
                <li>
                  <a
                    className="transition-interactive interactive-link"
                    href="https://github.com/deepikagandla7456/devfabric/blob/main/CONTRIBUTING.md"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Contributing Guide
                  </a>
                </li>
                <li>
                  <a
                    className="transition-interactive interactive-link"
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
                  <a href="/docs" target="_blank" rel="noopener noreferrer">
                    API docs
                  </a>
                </li>
                <li>
                  <a href="/api/health" target="_blank" rel="noopener noreferrer">
                    API status
                  </a>
                </li>
                <li>
                  <a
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