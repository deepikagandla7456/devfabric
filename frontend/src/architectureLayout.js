export const NODE_WIDTH = 176;
export const NODE_HEIGHT = 46;
const GAP_X = 20;
const GAP_Y = 30;
const LAYER_GAP = 56;
const LEFT = 84;
const TOP = 20;
const MAX_PER_ROW = 6;

export function shortName(path) {
  const parts = path.split('/');
  const name = parts[parts.length - 1];
  // These names say nothing without their folder.
  return /^(index|__init__|__main__|main)\./.test(name) && parts.length > 1
    ? parts.slice(-2).join('/')
    : name;
}

export function shorten(text, length) {
  return text.length > length ? `…${text.slice(1 - length)}` : text;
}

/** Modules on a cycle, with the cycle that they belong to. */
export function cycleOf(cycles) {
  const result = new Map();
  cycles.forEach((cycle) => cycle.modules.forEach((path) => result.set(path, cycle)));
  return result;
}

/**
 * Places the highest layer at the top, so that arrows point down.
 * Modules stand close to the modules that use them to avoid crossing lines.
 */
export function layoutArchitecture({ layers, dependencies }) {
  const widest = Math.min(MAX_PER_ROW, Math.max(1, ...layers.map((paths) => paths.length)));
  const width = LEFT + widest * (NODE_WIDTH + GAP_X);
  const usedBy = new Map();
  dependencies.forEach(({ source, target }) => {
    usedBy.set(target, [...(usedBy.get(target) || []), source]);
  });

  const positions = new Map();
  const bands = [];
  let y = TOP;
  for (let layer = layers.length - 1; layer >= 0; layer -= 1) {
    const middle = (path) => {
      const placed = (usedBy.get(path) || []).filter((source) => positions.has(source));
      if (!placed.length) return Number.MAX_SAFE_INTEGER;
      return placed.reduce((sum, source) => sum + positions.get(source).x, 0) / placed.length;
    };
    const paths = layers[layer]
      .map((path) => [middle(path), path])
      .sort(([a, first], [b, second]) => a - b || first.localeCompare(second))
      .map(([, path]) => path);
    const top = y;
    for (let start = 0; start < paths.length; start += MAX_PER_ROW) {
      const row = paths.slice(start, start + MAX_PER_ROW);
      const indent = ((widest - row.length) * (NODE_WIDTH + GAP_X)) / 2;
      row.forEach((path, index) => {
        positions.set(path, { x: LEFT + indent + index * (NODE_WIDTH + GAP_X), y });
      });
      y += NODE_HEIGHT + GAP_Y;
    }
    bands.push({ layer, y: top - 12, height: y - top - GAP_Y + 24 });
    y += LAYER_GAP - GAP_Y;
  }
  return { positions, bands, width, height: Math.max(y - LAYER_GAP + 32, 80) };
}

/** The line between two modules: down to a lower layer, or around the side within a layer. */
export function edgePath(from, to) {
  const center = NODE_WIDTH / 2;
  if (to.y > from.y) {
    const start = [from.x + center, from.y + NODE_HEIGHT];
    const end = [to.x + center, to.y - 2];
    const bend = (end[1] - start[1]) / 2;
    return `M ${start.join(' ')} C ${start[0]} ${start[1] + bend}, ${end[0]} ${end[1] - bend}, ${end.join(' ')}`;
  }
  const side = from.x <= to.x ? 1 : -1;
  const startX = from.x + center + side * 24;
  const endX = to.x + center - side * 24;
  if (to.y < from.y) {
    const endY = to.y + NODE_HEIGHT + 2;
    return `M ${startX} ${from.y} C ${startX} ${from.y - 26}, ${endX} ${endY + 26}, ${endX} ${endY}`;
  }
  // Within a row, lines to the right run above the modules and lines to the left run below them.
  const edge = side > 0 ? from.y : from.y + NODE_HEIGHT;
  const bend = edge - side * 24;
  return `M ${startX} ${edge} C ${startX} ${bend}, ${endX} ${bend}, ${endX} ${edge - side * 2}`;
}
