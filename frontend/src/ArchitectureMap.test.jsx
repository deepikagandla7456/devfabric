import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import ArchitectureMap, { ArchitectureDiagram } from './ArchitectureMap';

const module = (path, layer, uses, usedBy, packages = []) => ({
  path,
  language: 'python',
  folder: path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '',
  lines: 1,
  layer,
  uses,
  used_by: usedBy,
  packages,
});
const dependency = (source, target, typeOnly = false) => ({ source, target, line: 1, type_only: typeOnly });

const ARCHITECTURE = {
  modules: [
    module('app/main.py', 2, 1, 0, ['fastapi']),
    module('app/orders.py', 1, 2, 2),
    module('app/users.py', 1, 1, 1),
    module('app/db.py', 0, 0, 1),
  ],
  dependencies: [
    dependency('app/main.py', 'app/orders.py'),
    dependency('app/orders.py', 'app/users.py'),
    dependency('app/users.py', 'app/orders.py'),
    dependency('app/orders.py', 'app/db.py', true),
  ],
  layers: [['app/db.py'], ['app/orders.py', 'app/users.py'], ['app/main.py']],
  cycles: [{ modules: ['app/orders.py', 'app/users.py'], path: ['app/orders.py', 'app/users.py', 'app/orders.py'] }],
  unresolved: [{ source: 'app/db.py', line: 3, name: '.settings' }],
  skipped: [{ path: 'app/old.py', reason: 'Syntax error in line 1.' }],
};

const node = (name) => screen.getByRole('button', { name: new RegExp(`^${name}, layer`) });
const isDimmed = (element) => element.classList.contains('is-dimmed');

test('shows modules, problems and how modules are connected', () => {
  const { container } = render(<ArchitectureDiagram architecture={ARCHITECTURE} />);
  expect(node('app/orders.py').getAttribute('aria-label')).toBe(
    'app/orders.py, layer 1, uses 2, used by 2, in an import cycle'
  );
  expect(container.querySelectorAll('.arch-edge')).toHaveLength(4);
  expect(container.querySelectorAll('.arch-edge.is-cycle')).toHaveLength(2);
  expect(container.querySelectorAll('.arch-edge.is-type')).toHaveLength(1);
  expect(container.textContent).toContain('app/orders.py → app/users.py → app/orders.py');
  expect(container.textContent).toContain('.settings in app/db.py, line 3');
  expect(container.textContent).toContain('app/old.py: Syntax error in line 1.');
});

test('an import for types within a cycle is not marked as its cause', () => {
  const paths = ['a.py', 'b.py', 'c.py'];
  const { container } = render(
    <ArchitectureDiagram
      architecture={{
        modules: paths.map((path) => module(path, 0, 1, 1)),
        dependencies: [
          dependency('a.py', 'b.py'),
          dependency('a.py', 'c.py', true),
          dependency('b.py', 'c.py'),
          dependency('c.py', 'a.py'),
        ],
        layers: [paths],
        cycles: [{ modules: paths, path: [...paths, 'a.py'] }],
        unresolved: [],
        skipped: [],
      }}
    />
  );
  expect(container.querySelectorAll('.arch-edge.is-cycle')).toHaveLength(3);
  expect(container.querySelectorAll('.arch-edge.is-type.is-cycle')).toHaveLength(0);
});

test('selecting a module highlights its neighbours and lists them', () => {
  const { container } = render(<ArchitectureDiagram architecture={ARCHITECTURE} />);
  fireEvent.click(node('app/users.py'));
  expect(node('app/users.py').getAttribute('aria-pressed')).toBe('true');
  expect(['app/main.py', 'app/db.py', 'app/orders.py'].map((name) => isDimmed(node(name)))).toEqual([true, true, false]);
  expect(container.querySelectorAll('.arch-edge.is-dimmed')).toHaveLength(2);

  const details = screen.getByRole('region', { name: 'Details of app/users.py' });
  fireEvent.click(within(details).getAllByRole('button', { name: 'app/orders.py' })[0]);
  const next = screen.getByRole('region', { name: 'Details of app/orders.py' });
  expect(next.textContent).toContain('Uses (2)');
  expect(next.textContent).toContain('Used by (2)');

  fireEvent.click(node('app/orders.py'));
  expect(screen.queryByRole('region', { name: /Details/ })).toBeNull();
  expect(container.querySelectorAll('.is-dimmed')).toHaveLength(0);
});

test('works with the keyboard', () => {
  render(<ArchitectureDiagram architecture={ARCHITECTURE} />);
  expect(node('app/main.py').getAttribute('tabindex')).toBe('0');
  fireEvent.keyDown(node('app/main.py'), { key: 'Enter' });
  expect(screen.getByRole('region', { name: 'Details of app/main.py' }).textContent).toContain('packages: fastapi');
  fireEvent.keyDown(node('app/main.py'), { key: 'Escape' });
  expect(screen.queryByRole('region', { name: /Details/ })).toBeNull();
  fireEvent.keyDown(node('app/db.py'), { key: ' ' });
  expect(node('app/db.py').getAttribute('aria-pressed')).toBe('true');
});

test('search highlights matches, and Enter selects the first one', () => {
  render(<ArchitectureDiagram architecture={ARCHITECTURE} />);
  const search = screen.getByRole('searchbox', { name: 'Find a module' });
  fireEvent.change(search, { target: { value: 'USERS' } });
  expect(screen.getByRole('status').textContent).toBe('1 module found');
  expect(isDimmed(node('app/users.py'))).toBe(false);
  expect(isDimmed(node('app/orders.py'))).toBe(true);
  fireEvent.keyDown(search, { key: 'Enter' });
  expect(search.value).toBe('');
  expect(screen.getByRole('region', { name: 'Details of app/users.py' })).toBeTruthy();
});

test('zoom changes the size and stops at its limits', () => {
  const { container } = render(<ArchitectureDiagram architecture={ARCHITECTURE} />);
  const svg = container.querySelector('.arch-scroll svg');
  const width = Number(svg.getAttribute('width'));
  const [zoomIn, zoomOut] = ['Zoom in', 'Zoom out'].map((name) => screen.getByRole('button', { name }));
  for (let index = 0; index < 3; index += 1) fireEvent.click(zoomIn);
  expect(Number(svg.getAttribute('width'))).toBe(width * 2);
  expect(zoomIn.disabled).toBe(true);
  for (let index = 0; index < 5; index += 1) fireEvent.click(zoomOut);
  expect(Number(svg.getAttribute('width'))).toBe(width / 2);
  expect(zoomOut.disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Reset zoom' }));
  expect(Number(svg.getAttribute('width'))).toBe(width);
});

describe('choosing files', () => {
  const realFetch = global.fetch;
  let requests;
  const answer = (status, body) => ({ ok: status === 200, status, json: async () => body });
  const file = (path, content) => ({ name: path.split('/').pop(), webkitRelativePath: path, text: async () => content });
  const choose = (...files) => {
    const input = screen.getByLabelText('Choose folder');
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    fireEvent.change(input);
  };

  beforeEach(() => {
    requests = [];
    global.fetch = (url, options) => {
      requests.push({ url, headers: options.headers, body: JSON.parse(options.body) });
      return Promise.resolve(answer(200, ARCHITECTURE));
    };
  });
  afterEach(() => {
    global.fetch = realFetch;
  });

  test('sends only source files of the project and shows the map', async () => {
    render(<ArchitectureMap apiKey=" key " />);
    choose(
      file('shop/a.py', 'import b'),
      file('shop/readme.md', ''),
      file('shop/node_modules/x/index.js', ''),
      file('shop/.venv/y.py', ''),
      file('shop/web/c.tsx', 'x')
    );
    await waitFor(() => expect(screen.getByText('4 modules, 3 layers, 1 import cycle')).toBeTruthy());
    expect(requests).toEqual([
      {
        url: '/api/ai/architecture',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer key' },
        body: { files: [{ path: 'shop/a.py', content: 'import b' }, { path: 'shop/web/c.tsx', content: 'x' }] },
      },
    ]);
    expect(node('app/main.py')).toBeTruthy();
  });

  test('explains problems', async () => {
    render(<ArchitectureMap />);
    choose(file('shop/readme.md', ''));
    expect(screen.getByRole('alert').textContent).toBe('Choose Python, JavaScript or TypeScript files.');
    expect(requests).toEqual([]);

    global.fetch = async () => answer(422, { detail: 'A project may contain at most 20 files.' });
    choose(file('a.py', ''));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('at most 20 files'));

    global.fetch = async () => ({ ok: false, status: 502, json: async () => JSON.parse('<') });
    choose(file('a.py', ''));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('The request failed (502).'));
  });

  test('a slow answer does not replace a newer one', async () => {
    const waiting = [];
    global.fetch = () => new Promise((resolve) => waiting.push(resolve));
    render(<ArchitectureMap />);
    choose(file('old.py', ''));
    await waitFor(() => expect(waiting).toHaveLength(1));
    choose(file('new.py', ''));
    await waitFor(() => expect(waiting).toHaveLength(2));
    waiting[1](answer(200, { ...ARCHITECTURE, cycles: [] }));
    await waitFor(() => expect(screen.getByText('4 modules, 3 layers, 0 import cycles')).toBeTruthy());
    waiting[0](answer(200, ARCHITECTURE));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByText('4 modules, 3 layers, 0 import cycles')).toBeTruthy();
  });
});
