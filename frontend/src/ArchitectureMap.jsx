import React, { useMemo, useRef, useState } from 'react';
import {
  NODE_HEIGHT,
  NODE_WIDTH,
  cycleOf,
  edgePath,
  layoutArchitecture,
  shortName,
  shorten,
} from './architectureLayout';
import './ArchitectureMap.css';

const SOURCE_FILE = /\.(pyi?|[cm]?[jt]sx?)$/i;
const OTHER_FOLDERS = /(^|\/)(node_modules|dist|build|coverage|venv|__pycache__|\.[^/]+)\//;
const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2];

const count = (number, one, many) => `${number} ${number === 1 ? one : many}`;

function errorText(body, status) {
  if (typeof body?.detail === 'string') return body.detail;
  if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  return `The request failed (${status}).`;
}

function ModuleLinks({ title, paths, onSelect }) {
  return (
    <div>
      <h4>
        {title} ({paths.length})
      </h4>
      {paths.length > 0 && (
        <ul>
          {paths.map((path) => (
            <li key={path}>
              <button type="button" className="arch-link" onClick={() => onSelect(path)}>
                {path}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The diagram of an answer of `/api/ai/architecture`. */
export function ArchitectureDiagram({ architecture }) {
  const { modules, dependencies, cycles, unresolved, skipped } = architecture;
  const [selected, setSelected] = useState(null);
  const [query, setQuery] = useState('');
  const [zoom, setZoom] = useState(1);
  const layout = useMemo(() => layoutArchitecture(architecture), [architecture]);
  const onCycle = useMemo(() => cycleOf(cycles), [cycles]);

  const module = modules.find(({ path }) => path === selected);
  const uses = dependencies.filter(({ source }) => source === selected).map(({ target }) => target);
  const usedBy = dependencies.filter(({ target }) => target === selected).map(({ source }) => source);
  const search = query.trim().toLowerCase();
  const matches = search ? modules.filter(({ path }) => path.toLowerCase().includes(search)) : [];
  const shown = new Set(
    search ? matches.map(({ path }) => path) : selected ? [selected, ...uses, ...usedBy] : modules.map(({ path }) => path)
  );

  const choose = (path) => {
    setQuery('');
    setSelected(path);
  };
  const toggle = (path) => choose(path === selected && !search ? null : path);
  const step = ZOOM_STEPS.indexOf(zoom);

  return (
    <>
      <div className="arch-toolbar">
        <label>
          Find a module{' '}
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && matches.length) {
                event.preventDefault();
                choose(matches[0].path);
              }
            }}
          />
        </label>
        <span role="status">{search && count(matches.length, 'module found', 'modules found')}</span>
        <div className="arch-zoom" role="group" aria-label="Zoom">
          <button
            type="button"
            className="btn-secondary"
            aria-label="Zoom out"
            disabled={step === 0}
            onClick={() => setZoom(ZOOM_STEPS[step - 1])}
          >
            −
          </button>
          <button type="button" className="btn-secondary" onClick={() => setZoom(1)} aria-label="Reset zoom">
            {Math.round(zoom * 100)}%
          </button>
          <button
            type="button"
            className="btn-secondary"
            aria-label="Zoom in"
            disabled={step === ZOOM_STEPS.length - 1}
            onClick={() => setZoom(ZOOM_STEPS[step + 1])}
          >
            +
          </button>
        </div>
      </div>

      <div className="arch-scroll">
        <svg
          width={layout.width * zoom}
          height={layout.height * zoom}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          role="group"
          aria-label="Modules by layer. Arrows point to the imported module."
        >
          <defs>
            {['normal', 'cycle'].map((kind) => (
              <marker
                key={kind}
                id={`arch-arrow-${kind}`}
                markerWidth="8"
                markerHeight="8"
                refX="6"
                refY="3.5"
                orient="auto"
                markerUnits="userSpaceOnUse"
              >
                <polygon points="0 0, 7 3.5, 0 7" className={`arch-arrow-${kind}`} />
              </marker>
            ))}
          </defs>
          {layout.bands.map((band) => (
            <g key={band.layer}>
              <rect x="0" y={band.y} width={layout.width - 4} height={band.height} rx="8" className="arch-band" />
              <text x="12" y={band.y + band.height / 2 + 4} className="arch-band-label">
                Layer {band.layer}
              </text>
            </g>
          ))}
          {dependencies.map(({ source, target, type_only: typeOnly }) => {
            const inCycle = !typeOnly && onCycle.has(source) && onCycle.get(source) === onCycle.get(target);
            const visible = search
              ? shown.has(source) && shown.has(target)
              : !selected || source === selected || target === selected;
            return (
              <path
                key={`${source} ${target}`}
                d={edgePath(layout.positions.get(source), layout.positions.get(target))}
                className={`arch-edge${inCycle ? ' is-cycle' : ''}${typeOnly ? ' is-type' : ''}${
                  visible ? '' : ' is-dimmed'
                }`}
                markerEnd={`url(#arch-arrow-${inCycle ? 'cycle' : 'normal'})`}
              />
            );
          })}
          {modules.map((item) => {
            const { x, y } = layout.positions.get(item.path);
            const inCycle = onCycle.has(item.path);
            return (
              <g
                key={item.path}
                transform={`translate(${x}, ${y})`}
                className={`arch-node${item.path === selected ? ' is-selected' : ''}${inCycle ? ' is-cycle' : ''}${
                  shown.has(item.path) ? '' : ' is-dimmed'
                }`}
                role="button"
                tabIndex={0}
                aria-pressed={item.path === selected}
                aria-label={`${item.path}, layer ${item.layer}, uses ${item.uses}, used by ${item.used_by}${
                  inCycle ? ', in an import cycle' : ''
                }`}
                onClick={() => toggle(item.path)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    toggle(item.path);
                  } else if (event.key === 'Escape') {
                    choose(null);
                  }
                }}
              >
                <title>{item.path}</title>
                <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx="6" />
                <text x="10" y="19" className="arch-node-name">
                  {shorten(shortName(item.path), 21)}
                </text>
                <text x="10" y="36" className="arch-node-detail">
                  {inCycle ? '⟳ cycle · ' : ''}
                  {shorten(item.folder || item.language, inCycle ? 16 : 26)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="arch-legend">
        Arrows point to the imported module. Layer 0 imports no other module. Dashed lines are only needed for types.
      </p>

      {module ? (
        <section className="arch-details" aria-label={`Details of ${module.path}`}>
          <h3>{module.path}</h3>
          <p>
            Layer {module.layer}, {module.language}, {count(module.lines, 'line', 'lines')}
            {module.packages.length > 0 && `, packages: ${module.packages.join(', ')}`}
          </p>
          <div className="arch-columns">
            <ModuleLinks title="Uses" paths={uses} onSelect={choose} />
            <ModuleLinks title="Used by" paths={usedBy} onSelect={choose} />
          </div>
          <button type="button" className="btn-secondary" onClick={() => choose(null)}>
            Show all modules
          </button>
        </section>
      ) : (
        <p className="arch-legend">Select a module to see what it uses and what uses it.</p>
      )}

      {cycles.length > 0 && (
        <section className="arch-problems">
          <h3>Import cycles</h3>
          <ul>
            {cycles.map(({ modules: paths, path }) => (
              <li key={paths[0]}>
                <code>{path.join(' → ')}</code>
                {paths.length > path.length - 1 && ` (${paths.length} modules in total)`}
              </li>
            ))}
          </ul>
        </section>
      )}
      {unresolved.length > 0 && (
        <section className="arch-problems">
          <h3>Imports that aren’t in the chosen files</h3>
          <ul>
            {unresolved.map(({ source, line, name }) => (
              <li key={`${source} ${line} ${name}`}>
                <code>{name}</code> in {source}, line {line}
              </li>
            ))}
          </ul>
        </section>
      )}
      {skipped.length > 0 && (
        <section className="arch-problems">
          <h3>Files that couldn’t be read</h3>
          <ul>
            {skipped.map(({ path, reason }) => (
              <li key={path}>
                {path}: {reason}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** Lets the user choose source files and shows how they depend on each other. */
export default function ArchitectureMap({ apiKey = '' }) {
  const [architecture, setArchitecture] = useState(null);
  const [version, setVersion] = useState(0);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const latest = useRef(0);

  const load = async (event) => {
    const chosen = Array.from(event.target.files || []);
    event.target.value = ''; // The same files can be chosen again.
    if (!chosen.length) return;
    latest.current += 1;
    const request = latest.current;
    setError('');
    const pathOf = (file) => file.webkitRelativePath || file.name;
    const sources = chosen.filter((file) => SOURCE_FILE.test(pathOf(file)) && !OTHER_FOLDERS.test(pathOf(file)));
    if (!sources.length) {
      setStatus('');
      setError('Choose Python, JavaScript or TypeScript files.');
      return;
    }
    setStatus(`Reading ${count(sources.length, 'file', 'files')}…`);
    try {
      const files = await Promise.all(
        sources.map(async (file) => ({ path: pathOf(file), content: await file.text() }))
      );
      const headers = { 'Content-Type': 'application/json' };
      if (apiKey.trim()) headers.Authorization = `Bearer ${apiKey.trim()}`;
      const response = await fetch('/api/ai/architecture', {
        method: 'POST',
        headers,
        body: JSON.stringify({ files }),
      });
      const body = await response.json().catch(() => null);
      if (request !== latest.current) return;
      if (!response.ok || !body) throw new Error(errorText(body, response.status));
      setArchitecture(body);
      setVersion(request);
      setStatus(
        `${count(body.modules.length, 'module', 'modules')}, ${count(body.layers.length, 'layer', 'layers')}, ` +
          `${count(body.cycles.length, 'import cycle', 'import cycles')}`
      );
    } catch (problem) {
      if (request !== latest.current) return;
      setStatus('');
      setError(problem.message || 'The architecture couldn’t be loaded.');
    }
  };

  return (
    <section className="card" id="architecture" aria-labelledby="architecture-heading">
      <h2 id="architecture-heading">Architecture map</h2>
      <p>Choose the source files of a project to see its modules, layers and import cycles.</p>
      <div className="arch-toolbar">
        <label className="btn-secondary arch-choose">
          Choose files
          <input type="file" multiple onChange={load} />
        </label>
        <label className="btn-secondary arch-choose">
          Choose folder
          <input type="file" multiple webkitdirectory="" onChange={load} />
        </label>
        <span role="status">{status}</span>
      </div>
      {error && (
        <p className="arch-error" role="alert">
          {error}
        </p>
      )}
      {architecture && <ArchitectureDiagram key={version} architecture={architecture} />}
    </section>
  );
}
