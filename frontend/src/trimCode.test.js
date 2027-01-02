import { trimCode } from './trimCode';
import { getChangedRequestFields } from './resultState';

test('removes trailing spaces and surrounding blank lines', () => {
  expect(trimCode('\n  \r\ndef f():  \r\n\treturn 1\t\n\n   \n')).toBe('def f():\n\treturn 1');
});

test('keeps indentation and inner blank lines', () => {
  expect(trimCode('    a = 1\n\n    b = 2')).toBe('    a = 1\n\n    b = 2');
});

test('reduces whitespace-only input to nothing', () => {
  expect(trimCode(' \n\t\n')).toBe('');
});

test('does not mark a result outdated for formatting-only differences', () => {
  const result = { operation: 'explain', language: 'python', code: 'x = 1', context: '' };
  expect(getChangedRequestFields(result, { ...result, code: '\nx = 1  \n' })).toEqual([]);
  expect(getChangedRequestFields(result, { ...result, code: '  x = 1' })).toEqual(['source code']);
});
