import React, { useCallback, useEffect, useState } from 'react';
import './PipelineBuilder.css';
import {
  FALLBACK_RULES,
  SAMPLE_PIPELINE_CODE,
  STEP_PALETTE,
  createDefaultSteps,
  createStep,
  formatCsvList,
  moveStep,
  parseCsvList,
  serializeStepForApi,
  validatePipelineDraft,
} from './pipelineBuilder';

const LANGUAGES = ['python', 'javascript', 'typescript', 'java', 'cpp', 'go'];

export default function PipelineBuilder({ apiBase = '' }) {
  const [pipelineName, setPipelineName] = useState('Custom Security Pipeline');
  const [pipelineDescription, setPipelineDescription] = useState(
    'Select analyzer rules and filter findings by severity, rule ID, or line range.'
  );
  const [steps, setSteps] = useState(() => createDefaultSteps());
  const [availableRules, setAvailableRules] = useState(FALLBACK_RULES);
  const [savedPipelines, setSavedPipelines] = useState([]);
  const [activePipelineId, setActivePipelineId] = useState(null);

  const [code, setCode] = useState(SAMPLE_PIPELINE_CODE);
  const [language, setLanguage] = useState('python');
  const [runResult, setRunResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');
  const [announcement, setAnnouncement] = useState('');

  const [dragIndex, setDragIndex] = useState(null);
  const [dragOverIndex, setDragOverIndex] = useState(null);

  const loadMetadata = useCallback(async () => {
    try {
      const [rulesRes, pipesRes] = await Promise.all([
        fetch(`${apiBase}/api/ai/pipelines/rules`),
        fetch(`${apiBase}/api/ai/pipelines`),
      ]);
      if (rulesRes.ok) {
        const rulesData = await rulesRes.json();
        if (Array.isArray(rulesData.rules) && rulesData.rules.length > 0) {
          setAvailableRules(rulesData.rules);
        }
      }
      if (pipesRes.ok) {
        const pipesData = await pipesRes.json();
        if (Array.isArray(pipesData.pipelines)) {
          setSavedPipelines((prev) => {
            const byId = new Map(pipesData.pipelines.map((p) => [p.id, p]));
            for (const item of prev) {
              byId.set(item.id, item);
            }
            return Array.from(byId.values());
          });
        }
      }
    } catch {
      // Keep fallback rules when backend is unreachable.
    }
  }, [apiBase]);

  useEffect(() => {
    loadMetadata();
  }, [loadMetadata]);

  const handleAddStep = (type, insertAtIndex = null) => {
    const newStep = createStep(type);
    setSteps((prev) => {
      if (insertAtIndex === null || insertAtIndex < 0 || insertAtIndex > prev.length) {
        return [...prev, newStep];
      }
      const next = [...prev];
      next.splice(insertAtIndex, 0, newStep);
      return next;
    });
    setAnnouncement(`Added step ${newStep.name}.`);
  };

  const handleMoveStep = (fromIndex, toIndex) => {
    setSteps((prev) => {
      if (toIndex < 0 || toIndex >= prev.length || fromIndex === toIndex) {
        return prev;
      }
      const movedName = prev[fromIndex]?.name || 'Step';
      setAnnouncement(`Moved ${movedName} to position ${toIndex + 1} of ${prev.length}.`);
      return moveStep(prev, fromIndex, toIndex);
    });
  };

  const handleRemoveStep = (id) => {
    setSteps((prev) => {
      const target = prev.find((s) => s.id === id);
      if (target) {
        setAnnouncement(`Removed step ${target.name}.`);
      }
      return prev.filter((s) => s.id !== id);
    });
  };

  const handleToggleStep = (id) => {
    setSteps((prev) =>
      prev.map((step) => (step.id === id ? { ...step, enabled: !step.enabled } : step))
    );
  };

  const handleUpdateStepConfig = (id, key, value) => {
    setSteps((prev) =>
      prev.map((step) =>
        step.id === id ? { ...step, config: { ...step.config, [key]: value } } : step
      )
    );
  };

  const handleToggleRuleSelection = (stepId, ruleId) => {
    setSteps((prev) =>
      prev.map((step) => {
        if (step.id !== stepId) return step;
        const current = parseCsvList(step.config.rule_ids);
        const exists = current.includes(ruleId);
        const nextIds = exists ? current.filter((id) => id !== ruleId) : [...current, ruleId];
        return { ...step, config: { ...step.config, rule_ids: nextIds } };
      })
    );
  };

  const handleStepKeyDown = (event, index) => {
    if (event.altKey && event.key === 'ArrowUp') {
      event.preventDefault();
      handleMoveStep(index, index - 1);
    } else if (event.altKey && event.key === 'ArrowDown') {
      event.preventDefault();
      handleMoveStep(index, index + 1);
    }
  };

  const handleDragStartStep = (event, index) => {
    setDragIndex(index);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', String(index));
  };

  const handleDragStartPalette = (event, stepType) => {
    setDragIndex(null);
    event.dataTransfer.effectAllowed = 'copy';
    event.dataTransfer.setData('application/x-devfabric-step-type', stepType);
  };

  const handleDropOnStep = (event, targetIndex) => {
    event.preventDefault();
    const paletteType = event.dataTransfer.getData('application/x-devfabric-step-type');
    if (paletteType) {
      handleAddStep(paletteType, targetIndex);
    } else if (dragIndex !== null && dragIndex !== targetIndex) {
      handleMoveStep(dragIndex, targetIndex);
    }
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const handleDropOnCanvas = (event) => {
    event.preventDefault();
    const paletteType = event.dataTransfer.getData('application/x-devfabric-step-type');
    if (paletteType) {
      handleAddStep(paletteType);
    }
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const handleSavePipeline = async () => {
    setError('');
    setStatusMessage('');
    const validationErrors = validatePipelineDraft(pipelineName, steps);
    if (validationErrors.length > 0) {
      setError(validationErrors.join(' '));
      return;
    }

    setSaving(true);
    try {
      const response = await fetch(`${apiBase}/api/ai/pipelines`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: activePipelineId || undefined,
          name: pipelineName.trim(),
          description: pipelineDescription.trim(),
          steps: steps.map(serializeStepForApi),
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        const detail = Array.isArray(data.detail) ? data.detail.join(' ') : data.detail;
        throw new Error(detail || 'Failed to save pipeline.');
      }
      setActivePipelineId(data.id);
      setSavedPipelines((prev) => {
        const others = prev.filter((item) => item.id !== data.id);
        return [...others, data];
      });
      setStatusMessage(`Saved pipeline "${data.name}".`);
    } catch (err) {
      setError(err.message || 'Could not save pipeline.');
    } finally {
      setSaving(false);
    }
  };

  const handleLoadSaved = (pipeline) => {
    setActivePipelineId(pipeline.id);
    setPipelineName(pipeline.name);
    setPipelineDescription(pipeline.description || '');
    setSteps(
      (pipeline.steps || []).map((step) =>
        createStep(step.type, {
          id: step.id,
          name: step.name,
          enabled: step.enabled,
          config: step.config,
        })
      )
    );
    setStatusMessage(`Loaded pipeline "${pipeline.name}".`);
    setError('');
  };

  const handleDeleteSaved = async (pipelineId) => {
    setError('');
    setStatusMessage('');
    try {
      const response = await fetch(`${apiBase}/api/ai/pipelines/${encodeURIComponent(pipelineId)}`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || 'Failed to delete pipeline.');
      }
      setSavedPipelines((prev) => prev.filter((item) => item.id !== pipelineId));
      if (activePipelineId === pipelineId) {
        setActivePipelineId(null);
      }
      setStatusMessage('Deleted saved pipeline.');
    } catch (err) {
      setError(err.message || 'Could not delete pipeline.');
    }
  };

  const handleRunPipeline = async () => {
    setError('');
    setStatusMessage('');
    if (!code.trim()) {
      setError('Paste source code before running the pipeline.');
      return;
    }
    const validationErrors = validatePipelineDraft(pipelineName || 'Ad-hoc Pipeline', steps);
    if (validationErrors.length > 0) {
      setError(validationErrors.join(' '));
      return;
    }

    setLoading(true);
    try {
      const response = await fetch(`${apiBase}/api/ai/pipelines/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: pipelineName.trim() || 'Ad-hoc Pipeline',
          code,
          language,
          steps: steps.map(serializeStepForApi),
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        const detail = Array.isArray(data.detail) ? data.detail.join(' ') : data.detail;
        throw new Error(detail || 'Pipeline execution failed.');
      }
      setRunResult(data);
    } catch (err) {
      setError(err.message || 'Could not run analysis pipeline.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="pipeline-builder" aria-labelledby="pipeline-builder-heading">
      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>

      <div className="pipeline-header">
        <div>
          <h2 id="pipeline-builder-heading">Custom Analysis Pipeline Builder</h2>
          <p className="pipeline-subtitle">
            Chain rule selection with severity, rule ID, and line-range filters. Drag steps or use
            Move Up / Move Down (Alt + Arrow keys) to reorder.
          </p>
        </div>
      </div>

      <div className="pipeline-meta-row">
        <div className="pipeline-field">
          <label htmlFor="pipeline-name-input">Pipeline Name</label>
          <input
            id="pipeline-name-input"
            className="pipeline-input"
            type="text"
            value={pipelineName}
            onChange={(e) => setPipelineName(e.target.value)}
            placeholder="e.g. Python Security Gate"
          />
        </div>
        <div className="pipeline-field">
          <label htmlFor="pipeline-desc-input">Description</label>
          <input
            id="pipeline-desc-input"
            className="pipeline-input"
            type="text"
            value={pipelineDescription}
            onChange={(e) => setPipelineDescription(e.target.value)}
            placeholder="Optional description"
          />
        </div>
        <button
          type="button"
          className="pipeline-btn pipeline-btn-primary"
          onClick={handleSavePipeline}
          disabled={saving}
        >
          {saving ? 'Saving...' : 'Save Pipeline'}
        </button>
      </div>

      {savedPipelines.length > 0 && (
        <div className="pipeline-saved-bar" aria-label="Saved pipelines">
          <span className="pipeline-saved-label">Saved Pipelines:</span>
          {savedPipelines.map((item) => (
            <span className="pipeline-saved-chip" key={item.id}>
              <button
                type="button"
                className="pipeline-btn pipeline-btn-sm"
                onClick={() => handleLoadSaved(item)}
              >
                {item.name}
              </button>
              <button
                type="button"
                className="pipeline-btn pipeline-btn-sm pipeline-btn-danger"
                onClick={() => handleDeleteSaved(item.id)}
                aria-label={`Delete saved pipeline ${item.name}`}
              >
                Delete
              </button>
            </span>
          ))}
        </div>
      )}

      <div className="pipeline-workspace">
        <aside className="pipeline-palette" aria-label="Pipeline step palette">
          <h3>Step Palette</h3>
          <div className="palette-list">
            {STEP_PALETTE.map((item) => (
              <button
                key={item.type}
                type="button"
                className="palette-chip"
                draggable
                onDragStart={(e) => handleDragStartPalette(e, item.type)}
                onClick={() => handleAddStep(item.type)}
              >
                <span className="palette-chip-title">+ {item.label}</span>
                <span className="palette-chip-desc">{item.description}</span>
              </button>
            ))}
          </div>
        </aside>

        <div
          className="pipeline-canvas"
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDropOnCanvas}
          aria-label="Pipeline steps"
        >
          <h3>Pipeline Steps ({steps.length})</h3>
          <p className="pipeline-canvas-hint">
            Drag cards to reorder, drop a palette step here, or focus a card and press Alt+Up / Alt+Down.
          </p>

          {steps.length === 0 ? (
            <p className="pipeline-subtitle">No steps yet. Add a Select Rules step from the palette.</p>
          ) : (
            <ol className="pipeline-step-list">
              {steps.map((step, index) => (
                <li
                  key={step.id}
                  className={`pipeline-step-card${dragIndex === index ? ' is-dragging' : ''}${
                    dragOverIndex === index ? ' is-drag-over' : ''
                  }${!step.enabled ? ' is-disabled' : ''}`}
                  draggable
                  tabIndex={0}
                  onKeyDown={(e) => handleStepKeyDown(e, index)}
                  onDragStart={(e) => handleDragStartStep(e, index)}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragOverIndex(index);
                  }}
                  onDragLeave={() => setDragOverIndex(null)}
                  onDrop={(e) => {
                    e.stopPropagation();
                    handleDropOnStep(e, index);
                  }}
                  onDragEnd={() => {
                    setDragIndex(null);
                    setDragOverIndex(null);
                  }}
                  aria-label={`Step ${index + 1}: ${step.name}`}
                >
                  <div className="step-card-header">
                    <div className="step-card-title">
                      <span className="step-drag-handle" aria-hidden="true">
                        ::
                      </span>
                      <span className="step-order-badge">{index + 1}</span>
                      <strong>{step.name}</strong>
                      <span className="step-type-tag">{step.type}</span>
                    </div>

                    <div className="step-card-actions">
                      <label className="rule-checkbox-pill">
                        <input
                          type="checkbox"
                          checked={step.enabled}
                          onChange={() => handleToggleStep(step.id)}
                        />
                        Enabled
                      </label>
                      <button
                        type="button"
                        className="pipeline-btn pipeline-btn-sm"
                        onClick={() => handleMoveStep(index, index - 1)}
                        disabled={index === 0}
                        aria-label={`Move ${step.name} up`}
                      >
                        Up
                      </button>
                      <button
                        type="button"
                        className="pipeline-btn pipeline-btn-sm"
                        onClick={() => handleMoveStep(index, index + 1)}
                        disabled={index === steps.length - 1}
                        aria-label={`Move ${step.name} down`}
                      >
                        Down
                      </button>
                      <button
                        type="button"
                        className="pipeline-btn pipeline-btn-sm pipeline-btn-danger"
                        onClick={() => handleRemoveStep(step.id)}
                        aria-label={`Remove ${step.name}`}
                      >
                        Remove
                      </button>
                    </div>
                  </div>

                  {step.type === 'select_rules' && (
                    <div className="step-config-grid">
                      <div className="pipeline-field">
                        <label htmlFor={`lang-${step.id}`}>Language Scope (optional)</label>
                        <select
                          id={`lang-${step.id}`}
                          className="pipeline-select"
                          value={step.config.language || ''}
                          onChange={(e) => handleUpdateStepConfig(step.id, 'language', e.target.value)}
                        >
                          <option value="">All languages (match code)</option>
                          {LANGUAGES.map((lang) => (
                            <option key={lang} value={lang}>
                              {lang}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="pipeline-field">
                        <label htmlFor={`mode-${step.id}`}>Combine Mode</label>
                        <select
                          id={`mode-${step.id}`}
                          className="pipeline-select"
                          value={step.config.mode || 'append'}
                          onChange={(e) => handleUpdateStepConfig(step.id, 'mode', e.target.value)}
                        >
                          <option value="append">Append to findings</option>
                          <option value="replace">Replace current findings</option>
                        </select>
                      </div>

                      <div className="pipeline-field" style={{ gridColumn: '1 / -1' }}>
                        <label>Rules to Run (leave all unchecked to run every applicable rule)</label>
                        <div className="rule-checkbox-list">
                          {availableRules.map((rule) => {
                            const selected = parseCsvList(step.config.rule_ids).includes(rule.rule_id);
                            return (
                              <label className="rule-checkbox-pill" key={rule.rule_id}>
                                <input
                                  type="checkbox"
                                  checked={selected}
                                  onChange={() => handleToggleRuleSelection(step.id, rule.rule_id)}
                                />
                                <span>{rule.rule_id}</span>
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  )}

                  {step.type === 'filter_severity' && (
                    <div className="step-config-grid">
                      <div className="pipeline-field">
                        <label htmlFor={`sev-${step.id}`}>Minimum Severity</label>
                        <select
                          id={`sev-${step.id}`}
                          className="pipeline-select"
                          value={step.config.min_severity || 'warning'}
                          onChange={(e) =>
                            handleUpdateStepConfig(step.id, 'min_severity', e.target.value)
                          }
                        >
                          <option value="info">info (all)</option>
                          <option value="warning">warning and error</option>
                          <option value="error">error only</option>
                        </select>
                      </div>
                    </div>
                  )}

                  {step.type === 'filter_rules' && (
                    <div className="step-config-grid">
                      <div className="pipeline-field">
                        <label htmlFor={`inc-${step.id}`}>Include Rule IDs (comma-separated)</label>
                        <input
                          id={`inc-${step.id}`}
                          className="pipeline-input"
                          type="text"
                          value={formatCsvList(step.config.include_rule_ids)}
                          onChange={(e) =>
                            handleUpdateStepConfig(step.id, 'include_rule_ids', e.target.value)
                          }
                          placeholder="python.dangerous-eval-exec, python.bare-except"
                        />
                      </div>
                      <div className="pipeline-field">
                        <label htmlFor={`exc-${step.id}`}>Exclude Rule IDs (comma-separated)</label>
                        <input
                          id={`exc-${step.id}`}
                          className="pipeline-input"
                          type="text"
                          value={formatCsvList(step.config.exclude_rule_ids)}
                          onChange={(e) =>
                            handleUpdateStepConfig(step.id, 'exclude_rule_ids', e.target.value)
                          }
                          placeholder="python.print-call"
                        />
                      </div>
                    </div>
                  )}

                  {step.type === 'filter_line_range' && (
                    <div className="step-config-grid">
                      <div className="pipeline-field">
                        <label htmlFor={`start-${step.id}`}>Start Line</label>
                        <input
                          id={`start-${step.id}`}
                          className="pipeline-input"
                          type="number"
                          min="1"
                          value={step.config.start_line ?? ''}
                          onChange={(e) =>
                            handleUpdateStepConfig(step.id, 'start_line', e.target.value)
                          }
                        />
                      </div>
                      <div className="pipeline-field">
                        <label htmlFor={`end-${step.id}`}>End Line</label>
                        <input
                          id={`end-${step.id}`}
                          className="pipeline-input"
                          type="number"
                          min="1"
                          value={step.config.end_line ?? ''}
                          onChange={(e) =>
                            handleUpdateStepConfig(step.id, 'end_line', e.target.value)
                          }
                        />
                      </div>
                      <div className="pipeline-field">
                        <label>File-level findings</label>
                        <label className="rule-checkbox-pill">
                          <input
                            type="checkbox"
                            checked={Boolean(step.config.include_file_level)}
                            onChange={(e) =>
                              handleUpdateStepConfig(
                                step.id,
                                'include_file_level',
                                e.target.checked
                              )
                            }
                          />
                          Include findings without a line number
                        </label>
                      </div>
                    </div>
                  )}

                  {step.type === 'deduplicate' && (
                    <p className="pipeline-subtitle">
                      Removes duplicate findings with matching rule ID, line number, severity, and
                      message.
                    </p>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <div className="pipeline-runner">
        <div className="runner-controls">
          <h3>Run Pipeline on Code</h3>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <label htmlFor="pipeline-language-select" className="sr-only">
              Code language
            </label>
            <select
              id="pipeline-language-select"
              className="pipeline-select"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            >
              {LANGUAGES.map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="pipeline-btn pipeline-btn-primary"
              onClick={handleRunPipeline}
              disabled={loading}
            >
              {loading ? 'Running...' : 'Run Pipeline'}
            </button>
          </div>
        </div>

        <label htmlFor="pipeline-code-input" className="sr-only">
          Source code for pipeline
        </label>
        <textarea
          id="pipeline-code-input"
          className="pipeline-textarea"
          style={{ width: '100%' }}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder="Paste source code to analyze with your custom pipeline..."
        />

        {error && (
          <div className="pipeline-alert pipeline-alert-error" role="alert">
            {error}
          </div>
        )}
        {statusMessage && (
          <div className="pipeline-alert pipeline-alert-success" role="status">
            {statusMessage}
          </div>
        )}

        {runResult && (
          <div className="pipeline-results" aria-label="Pipeline execution results">
            <div>
              <h4>
                Step-by-Step Trace ({runResult.rules_checked} rule
                {runResult.rules_checked === 1 ? '' : 's'} checked)
              </h4>
              <div className="step-trace-list">
                {(runResult.steps || []).map((stepTrace) => (
                  <div className="step-trace-card" key={stepTrace.step_id}>
                    <div className="step-trace-header">
                      <span>{stepTrace.step_name}</span>
                      <span className="step-count-badge">
                        {stepTrace.input_count} &rarr; {stepTrace.output_count}
                      </span>
                    </div>
                    {!stepTrace.enabled ? (
                      <p className="pipeline-subtitle">Skipped (disabled)</p>
                    ) : stepTrace.findings.length === 0 ? (
                      <p className="pipeline-subtitle">0 findings after this step.</p>
                    ) : (
                      <ul style={{ margin: 0, paddingLeft: '16px', fontSize: '0.8rem' }}>
                        {stepTrace.findings.map((f, idx) => (
                          <li key={`${stepTrace.step_id}-${idx}`}>
                            <strong>{f.rule_id}</strong>
                            {f.line ? ` (line ${f.line})` : ''}: {f.message}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div>
              <h4>Final Findings ({runResult.count})</h4>
              {runResult.findings.length === 0 ? (
                <p className="pipeline-subtitle">No findings matched the pipeline filters.</p>
              ) : (
                <div className="pipeline-findings-list">
                  {runResult.findings.map((finding, idx) => (
                    <div
                      key={`${finding.rule_id}-${finding.line}-${idx}`}
                      className={`pipeline-finding-item severity-${finding.severity}`}
                    >
                      <div className="pipeline-finding-meta">
                        <strong>{finding.severity.toUpperCase()}</strong>
                        <span>{finding.rule_id}</span>
                        {finding.line && <span>Line {finding.line}</span>}
                      </div>
                      <div>{finding.message}</div>
                      {finding.suggestion && (
                        <div className="pipeline-subtitle">Fix: {finding.suggestion}</div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
