import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import Collapsible, { isLongCode } from './Collapsible';

const longText = Array.from({ length: 30 }, (_, i) => `line ${i}`).join('\n');

test('leaves short blocks without a button', () => {
  render(<Collapsible text="x = 1" label="code"><pre>x = 1</pre></Collapsible>);
  expect(screen.queryByRole('button')).toBeNull();
});

test('starts long blocks collapsed and toggles them', () => {
  render(<Collapsible text={longText} label="code"><pre>{longText}</pre></Collapsible>);
  const button = screen.getByRole('button', { name: 'Expand code' });
  const region = document.getElementById(button.getAttribute('aria-controls'));
  expect(button.getAttribute('aria-expanded')).toBe('false');
  expect(region.className).toBe('is-collapsed');

  fireEvent.click(button);
  expect(screen.getByRole('button', { name: 'Collapse code' }).getAttribute('aria-expanded')).toBe('true');
  expect(region.className).toBe('');
});

test('counts wrapped lines', () => {
  expect(isLongCode('a'.repeat(2000))).toBe(true);
  expect(isLongCode('a\n'.repeat(10))).toBe(false);
});
