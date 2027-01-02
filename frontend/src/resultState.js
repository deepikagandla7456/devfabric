/**
 * Helpers for associating displayed analysis results with the exact request
 * snapshot that produced them and detecting when editor inputs diverge.
 *
 * State policy:
 * - Changing operation, language, source code, or relevant context retains the
 *   previous result rather than discarding it unexpectedly, while flagging the
 *   result as outdated and keeping it labeled with its original request metadata.
 * - Switching inputs back to match the snapshot clears the outdated status.
 * - Context changes do not mark `generate-tests` results outdated because test
 *   generation requests do not include context.
 * - Users can explicitly dismiss a retained result via "Clear Result".
 * - Starting a new run clears the previous result so errors and fresh outputs
 *   are never mixed with older results.
 */

import { trimCode } from './trimCode';

export const LANGUAGE_LABELS = {
  python: 'Python',
  javascript: 'JavaScript',
  typescript: 'TypeScript',
};

export function getLanguageLabel(language) {
  return LANGUAGE_LABELS[language] || language;
}

export function createResultSnapshot({ operation, operationLabel, language, code, context, data }) {
  return {
    operation,
    operationLabel,
    language,
    languageLabel: getLanguageLabel(language),
    code,
    context: operation === 'generate-tests' ? '' : context,
    data,
  };
}

export function getChangedRequestFields(result, current) {
  if (!result || !current) {
    return [];
  }

  const changed = [];
  if (result.operation !== current.operation) {
    changed.push('operation');
  }
  if (result.language !== current.language) {
    changed.push('language');
  }
  // Compare what would be sent, so formatting-only edits keep the result current.
  if (trimCode(result.code) !== trimCode(current.code)) {
    changed.push('source code');
  }
  if (result.operation !== 'generate-tests' && result.context !== current.context) {
    changed.push('context');
  }

  return changed;
}

export function formatChangedFields(changedFields) {
  if (changedFields.length === 0) {
    return '';
  }
  if (changedFields.length === 1) {
    return changedFields[0];
  }
  if (changedFields.length === 2) {
    return `${changedFields[0]} and ${changedFields[1]}`;
  }
  return `${changedFields.slice(0, -1).join(', ')}, and ${changedFields[changedFields.length - 1]}`;
}
