import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';

test('operation choices expose native radio names, descriptions and selection', () => {
  const previous = global.IS_REACT_ACT_ENVIRONMENT;
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    act(() => root.render(<App />));
    const group = container.querySelector('[role="radiogroup"]');
    const radios = [...group.querySelectorAll('input[type="radio"]')];
    expect(group.getAttribute('aria-label')).toBe('Analysis operation');
    expect(radios).toHaveLength(3);
    for (const radio of radios) {
      expect(document.getElementById(radio.getAttribute('aria-labelledby')).textContent).toBeTruthy();
      expect(document.getElementById(radio.getAttribute('aria-describedby')).textContent).toBeTruthy();
    }
    expect(radios[0].checked).toBe(true);
    act(() => radios[1].click());
    expect(radios[1].checked).toBe(true);
    expect(radios[0].checked).toBe(false);
    expect(container.querySelector('.editor-meta[aria-live="polite"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="Programming language"]')).not.toBeNull();
    expect(container.querySelector('[aria-label="Code to analyze"]')).not.toBeNull();
  } finally {
    act(() => root.unmount());
    container.remove();
    global.IS_REACT_ACT_ENVIRONMENT = previous;
  }
});
