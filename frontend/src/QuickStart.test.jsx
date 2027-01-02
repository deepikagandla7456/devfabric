import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import QuickStart from './QuickStart';

let host;
let root;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.clear();
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

function renderGuide() {
  act(() => root.render(<QuickStart />));
}

function clickButton(label) {
  const button = [...host.querySelectorAll('button, label.op-card')].find(el => el.textContent === label);
  act(() => button.click());
}

test('walks through all steps and remembers completion', () => {
  renderGuide();
  const dialog = host.querySelector('dialog');
  expect(dialog.open).toBe(true);
  expect(dialog.querySelector('h2').textContent).toBe('Explain Code');
  clickButton('Next');
  expect(dialog.querySelector('h2').textContent).toBe('Generate Tests');
  clickButton('Back');
  expect(dialog.querySelector('h2').textContent).toBe('Explain Code');
  clickButton('Next');
  clickButton('Next');
  expect(dialog.querySelector('h2').textContent).toBe('Find Bugs');
  clickButton('Finish');
  expect(dialog.open).toBe(false);
  expect(localStorage.getItem('devfabric.quick-start.dismissed')).toBe('true');
  clickButton('Quick Start');
  expect(dialog.open).toBe(true);
  expect(dialog.querySelector('h2').textContent).toBe('Explain Code');
});

test('skip persists across a fresh mount', () => {
  renderGuide();
  clickButton('Skip');
  act(() => root.unmount());
  root = createRoot(host);
  renderGuide();
  expect(host.querySelector('dialog').open).toBe(false);
  clickButton('Quick Start');
  expect(host.querySelector('dialog').open).toBe(true);
});
