import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import App from './App';

test('all rendered controls and links use the shared interaction styles', () => {
  const container = document.createElement('div');
  container.innerHTML = renderToStaticMarkup(<App />);
  const controls = [...container.querySelectorAll('button, a, select, input, textarea')];
  expect(controls.length).toBeGreaterThan(0);
  controls.forEach((control) => expect(control.classList.contains('transition-interactive')).toBe(true));
  expect(container.querySelectorAll('.op-card.hover-lift')).toHaveLength(3);
  expect(container.querySelector('.op-card.active input').checked).toBe(true);
});
