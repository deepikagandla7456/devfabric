/**
 * Pure helpers and defaults for the visual Custom Analysis Pipeline Builder.
 */

export const STEP_PALETTE = [
  {
    type: 'select_rules',
    label: 'Select Rules',
    shortLabel: 'Rules',
    description: 'Run all or selected rules from the RuleRegistry.',
    defaultConfig: {
      rule_ids: [],
      exclude_rule_ids: [],
      language: '',
      mode: 'append',
    },
  },
  {
    type: 'filter_severity',
    label: 'Filter by Severity',
    shortLabel: 'Severity',
    description: 'Keep findings at or above a minimum severity level.',
    defaultConfig: {
      min_severity: 'warning',
    },
  },
  {
    type: 'filter_rules',
    label: 'Filter by Rule ID',
    shortLabel: 'Rule ID',
    description: 'Include or exclude findings by specific rule IDs.',
    defaultConfig: {
      include_rule_ids: [],
      exclude_rule_ids: [],
    },
  },
  {
    type: 'filter_line_range',
    label: 'Filter by Line Range',
    shortLabel: 'Lines',
    description: 'Keep only findings within a line start/end range.',
    defaultConfig: {
      start_line: 1,
      end_line: 50,
      include_file_level: false,
    },
  },
  {
    type: 'deduplicate',
    label: 'Deduplicate Findings',
    shortLabel: 'Dedup',
    description: 'Remove duplicate findings across chained rule steps.',
    defaultConfig: {},
  },
];

export const FALLBACK_RULES = [
  { rule_id: 'python.syntax-error', name: 'Python Syntax Error', severity: 'error', languages: ['python'] },
  { rule_id: 'python.bare-except', name: 'Bare Except Clause', severity: 'warning', languages: ['python'] },
  { rule_id: 'python.silent-except', name: 'Silent Except Pass', severity: 'warning', languages: ['python'] },
  { rule_id: 'python.mutable-default-arg', name: 'Mutable Default Argument', severity: 'warning', languages: ['python'] },
  { rule_id: 'python.dangerous-eval-exec', name: 'Dangerous eval/exec Call', severity: 'error', languages: ['python'] },
  { rule_id: 'python.print-call', name: 'Print Call', severity: 'info', languages: ['python'] },
  { rule_id: 'python.none-comparison', name: 'Identity Comparison with None', severity: 'warning', languages: ['python'] },
  { rule_id: 'generic.loose-equality', name: 'Loose Equality Operator', severity: 'warning', languages: ['*'] },
  { rule_id: 'generic.eval-call', name: 'Dynamic eval() Call', severity: 'error', languages: ['*'] },
  { rule_id: 'generic.console-log', name: 'Console Log Statement', severity: 'info', languages: ['*'] },
];

export const SAMPLE_PIPELINE_CODE = `def process_items(items=[]):
    result = eval("1 + 1")
    if result == None:
        print("Empty result")
    try:
        return result
    except:
        pass`;

let nextStepCounter = 1;

export function createStep(type, overrides = {}) {
  const template = STEP_PALETTE.find((item) => item.type === type) || STEP_PALETTE[0];
  const id = overrides.id || `step-${Date.now()}-${nextStepCounter++}`;
  return {
    id,
    type: template.type,
    name: overrides.name || template.label,
    enabled: overrides.enabled !== undefined ? Boolean(overrides.enabled) : true,
    config: {
      ...template.defaultConfig,
      ...(overrides.config || {}),
    },
  };
}

export function createDefaultSteps() {
  return [
    createStep('select_rules', { id: 'step-select-default', name: 'Select Rules' }),
    createStep('filter_severity', {
      id: 'step-severity-default',
      name: 'Filter by Severity',
      config: { min_severity: 'warning' },
    }),
  ];
}

export function moveStep(steps, fromIndex, toIndex) {
  if (
    !Array.isArray(steps) ||
    fromIndex < 0 ||
    fromIndex >= steps.length ||
    toIndex < 0 ||
    toIndex >= steps.length ||
    fromIndex === toIndex
  ) {
    return steps;
  }
  const updated = [...steps];
  const [moved] = updated.splice(fromIndex, 1);
  updated.splice(toIndex, 0, moved);
  return updated;
}

export function parseCsvList(value) {
  if (Array.isArray(value)) {
    return value.map((item) => String(item).trim()).filter(Boolean);
  }
  if (typeof value !== 'string') return [];
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
}

export function formatCsvList(value) {
  if (Array.isArray(value)) return value.join(', ');
  return typeof value === 'string' ? value : '';
}

export function serializeStepForApi(step) {
  const cfg = step.config || {};
  let cleanConfig = {};

  if (step.type === 'select_rules') {
    const ruleIds = parseCsvList(cfg.rule_ids);
    const excludeIds = parseCsvList(cfg.exclude_rule_ids);
    if (ruleIds.length > 0) cleanConfig.rule_ids = ruleIds;
    if (excludeIds.length > 0) cleanConfig.exclude_rule_ids = excludeIds;
    if (typeof cfg.language === 'string' && cfg.language.trim()) {
      cleanConfig.language = cfg.language.trim().toLowerCase();
    }
    cleanConfig.mode = cfg.mode === 'replace' ? 'replace' : 'append';
  } else if (step.type === 'filter_severity') {
    cleanConfig.min_severity = cfg.min_severity || 'warning';
  } else if (step.type === 'filter_rules') {
    const inc = parseCsvList(cfg.include_rule_ids);
    const exc = parseCsvList(cfg.exclude_rule_ids);
    if (inc.length > 0) cleanConfig.include_rule_ids = inc;
    if (exc.length > 0) cleanConfig.exclude_rule_ids = exc;
  } else if (step.type === 'filter_line_range') {
    const start = Number.parseInt(cfg.start_line, 10);
    const end = Number.parseInt(cfg.end_line, 10);
    if (Number.isInteger(start) && start >= 1) cleanConfig.start_line = start;
    if (Number.isInteger(end) && end >= 1) cleanConfig.end_line = end;
    cleanConfig.include_file_level = Boolean(cfg.include_file_level);
  }

  return {
    id: step.id,
    type: step.type,
    name: step.name,
    enabled: Boolean(step.enabled),
    config: cleanConfig,
  };
}

export function validatePipelineDraft(name, steps) {
  const errors = [];
  if (!name || !name.trim()) {
    errors.push('Enter a pipeline name.');
  }
  if (!Array.isArray(steps) || steps.length === 0) {
    errors.push('Add at least one step to the pipeline.');
  } else if (!steps.some((step) => step.type === 'select_rules' && step.enabled)) {
    errors.push('Include at least one enabled Select Rules step.');
  }
  for (const step of steps || []) {
    if (step.type === 'filter_rules') {
      const inc = parseCsvList(step.config?.include_rule_ids);
      const exc = parseCsvList(step.config?.exclude_rule_ids);
      if (inc.length === 0 && exc.length === 0) {
        errors.push(`Step "${step.name}" needs at least one include or exclude rule ID.`);
      }
    }
    if (step.type === 'filter_line_range') {
      const start = Number.parseInt(step.config?.start_line, 10);
      const end = Number.parseInt(step.config?.end_line, 10);
      if (!Number.isInteger(start) && !Number.isInteger(end)) {
        errors.push(`Step "${step.name}" needs a start line and/or end line.`);
      } else if (Number.isInteger(start) && Number.isInteger(end) && start > end) {
        errors.push(`Step "${step.name}": start line cannot exceed end line.`);
      }
    }
  }
  return errors;
}
