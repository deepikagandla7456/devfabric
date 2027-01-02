import React, { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import CodeEditor from './CodeEditor';

test.each([
  ['python', 'def greet(name):\n    return "Hello"', 'def'],
  ['javascript', 'const greet = (name) => "Hello";', 'const'],
  ['typescript', 'interface User { name: string }', 'interface'],
])('highlights %s without changing the editable source', (language, source, keyword) => {
  const { container } = render(<CodeEditor value={source} language={language} onChange={jest.fn()} />);
  expect(screen.getByRole('textbox', { name: 'Code to analyze' })).toHaveValue(source);
  expect(container.querySelector('pre')).toHaveAttribute('aria-hidden', 'true');
  expect([...container.querySelectorAll('.token.keyword')].map((token) => token.textContent)).toContain(keyword);
});

test('accepts typing and updates when a sample, history entry, or language changes', () => {
  function Harness() {
    const [value, setValue] = useState('');
    return <CodeEditor value={value} onChange={setValue} language="python" />;
  }
  const { rerender, container } = render(<Harness />);
  const input = screen.getByRole('textbox', { name: 'Code to analyze' });
  fireEvent.change(input, { target: { value: 'return 42' } });
  expect(input).toHaveValue('return 42');
  expect(container.querySelector('.token.number')).toHaveTextContent('42');
  rerender(<CodeEditor value="const value: number = 1;" language="typescript" onChange={jest.fn()} invalid />);
  expect(screen.getByRole('textbox', { name: 'Code to analyze' })).toHaveValue('const value: number = 1;');
  expect(screen.getByRole('textbox')).toHaveAttribute('aria-invalid', 'true');
  rerender(<CodeEditor value="" language="javascript" onChange={jest.fn()} />);
  expect(screen.getByRole('textbox')).toHaveValue('');
  expect(screen.getByRole('textbox')).toHaveAttribute('aria-invalid', 'false');
});

test('escapes HTML source and falls back to plain text for other languages', () => {
  const source = '<img src=x onerror="alert(1)">';
  const { container } = render(<CodeEditor value={source} language="go" onChange={jest.fn()} />);
  expect(container.querySelector('pre')).toHaveTextContent(source);
  expect(container.querySelector('img')).toBeNull();
});

test('Tab remains available for focus navigation and Ctrl+Enter bubbles to app shortcuts', () => {
  const onKeyDown = jest.fn();
  render(<div onKeyDown={onKeyDown}><CodeEditor value="" language="python" onChange={jest.fn()} /></div>);
  const input = screen.getByRole('textbox', { name: 'Code to analyze' });
  expect(fireEvent.keyDown(input, { key: 'Tab', keyCode: 9 })).toBe(true);
  fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });
  expect(onKeyDown).toHaveBeenCalledTimes(2);
});
