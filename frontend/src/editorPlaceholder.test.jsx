import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import App from './App';

test('the code editor says what to paste', () => {
  const host = document.createElement('div');
  host.innerHTML = renderToStaticMarkup(<App />);
  const editor = host.querySelector('textarea[aria-label="Code to analyze"]');
  expect(editor.getAttribute('placeholder')).toMatch(/^Paste the code you want analyzed/);
});
