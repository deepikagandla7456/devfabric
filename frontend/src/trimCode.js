// Drops trailing whitespace and surrounding blank lines; indentation is kept.
export function trimCode(code) {
  return code
    .split(/\r\n|\r|\n/)
    .map((line) => line.trimEnd())
    .join('\n')
    .replace(/^\n+|\n+$/g, '');
}
