import { NODE_HEIGHT, cycleOf, edgePath, layoutArchitecture, shortName, shorten } from './architectureLayout';

const dependency = (source, target) => ({ source, target, line: 1, type_only: false });

test('puts higher layers above lower ones without overlapping modules', () => {
  const lowest = Array.from({ length: 8 }, (_, index) => `low${index}.js`);
  const { positions, bands, width, height } = layoutArchitecture({
    layers: [lowest, ['top.js']],
    dependencies: [dependency('top.js', 'low0.js')],
  });
  expect(bands.map(({ layer }) => layer)).toEqual([1, 0]);
  expect(positions.size).toBe(9);
  lowest.forEach((path) => expect(positions.get(path).y).toBeGreaterThan(positions.get('top.js').y + NODE_HEIGHT));
  // Eight modules need two rows, and every module has a place of its own inside the drawing.
  expect(new Set(lowest.map((path) => positions.get(path).y)).size).toBe(2);
  expect(new Set([...positions.values()].map(({ x, y }) => `${x} ${y}`)).size).toBe(9);
  positions.forEach(({ x, y }) => {
    expect(x).toBeLessThan(width);
    expect(y + NODE_HEIGHT).toBeLessThan(height);
  });
});

test('puts modules near the ones that use them', () => {
  const { positions } = layoutArchitecture({
    layers: [['a.js', 'z.js'], ['left.js', 'right.js']],
    dependencies: [dependency('left.js', 'z.js'), dependency('right.js', 'a.js')],
  });
  expect(positions.get('z.js').x).toBeLessThan(positions.get('a.js').x);
});

test('an empty project still has a size', () => {
  const layout = layoutArchitecture({ layers: [], dependencies: [] });
  expect(layout.positions.size).toBe(0);
  expect(layout.height).toBeGreaterThan(0);
  expect(layout.width).toBeGreaterThan(0);
});

test('lines between two modules never cover each other', () => {
  const numbers = (path) => path.match(/-?[\d.]+/g).map(Number);
  const down = numbers(edgePath({ x: 0, y: 0 }, { x: 200, y: 100 }));
  expect([down[1], down[7]]).toEqual([NODE_HEIGHT, 98]);
  const across = numbers(edgePath({ x: 0, y: 50 }, { x: 200, y: 50 }));
  expect([across[1], across[7]]).toEqual([50, 48]);
  expect(across[3]).toBeLessThan(50);
  const back = numbers(edgePath({ x: 200, y: 50 }, { x: 0, y: 50 }));
  expect([back[1], back[7]]).toEqual([50 + NODE_HEIGHT, 52 + NODE_HEIGHT]);
  expect(back[3]).toBeGreaterThan(50 + NODE_HEIGHT);
  const up = numbers(edgePath({ x: 0, y: 100 }, { x: 0, y: 0 }));
  expect([up[1], up[7]]).toEqual([100, NODE_HEIGHT + 2]);
});

test('names stay clear when they are short', () => {
  expect(shortName('src/pages/index.tsx')).toBe('pages/index.tsx');
  expect(shortName('app/__init__.py')).toBe('app/__init__.py');
  expect(shortName('index.js')).toBe('index.js');
  expect(shortName('app/models.py')).toBe('models.py');
  expect(shorten('abcdef', 6)).toBe('abcdef');
  expect(shorten('abcdefg', 6)).toBe('…cdefg');
});

test('finds the cycle of a module', () => {
  const cycle = { modules: ['a.js', 'b.js'], path: ['a.js', 'b.js', 'a.js'] };
  expect(cycleOf([cycle]).get('b.js')).toBe(cycle);
  expect(cycleOf([cycle]).has('c.js')).toBe(false);
});
