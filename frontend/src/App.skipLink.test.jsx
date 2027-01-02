import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
test('skip link targets and focuses the main content', () => {
  const previous = global.IS_REACT_ACT_ENVIRONMENT;
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    act(() => root.render(<App />));
    const link = container.querySelector('a');
    const main = container.querySelector('main');
    expect(link.textContent).toBe('Skip to main content');
    expect(link.getAttribute('href')).toBe('#main-content');
    expect(main.id).toBe('main-content');
    expect(main.tabIndex).toBe(-1);
    act(() => link.click());
    expect(document.activeElement).toBe(main);
  } finally {
    act(() => root.unmount());
    container.remove();
    global.IS_REACT_ACT_ENVIRONMENT = previous;
  }
});
