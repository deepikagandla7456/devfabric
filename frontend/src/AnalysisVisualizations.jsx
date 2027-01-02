import React, { useMemo, useState } from 'react';
import { buildCallTree, buildDataFlow, buildFlameGraph } from './codeVisualization';
import './AnalysisVisualizations.css';

const TABS = [
  { id: 'flame', label: 'Flame Graph' },
  { id: 'call-tree', label: 'Call Tree' },
  { id: 'data-flow', label: 'Data Flow Diagram' },
];

function CallTreeNode({ node, depth = 0 }) {
  const [expanded, setExpanded] = useState(true);
  const hasChildren = Array.isArray(node.children) && node.children.length > 0;

  return (
    <li className="call-tree-item">
      <div className="call-tree-row" style={{ paddingLeft: `${depth * 18}px` }}>
        {hasChildren ? (
          <button
            type="button"
            className="call-tree-toggle transition-interactive"
            onClick={() => setExpanded((prev) => !prev)}
            aria-expanded={expanded}
            aria-label={`${expanded ? 'Collapse' : 'Expand'} ${node.name}`}
          >
            {expanded ? '▾' : '▸'}
          </button>
        ) : (
          <span className="call-tree-leaf-dot" aria-hidden="true">•</span>
        )}
        <code className="call-tree-name">{node.name}()</code>
        <span className={`call-tree-badge kind-${node.kind}`}>
          {node.kind === 'internal' ? 'defined' : node.kind}
        </span>
        {node.recursive && <span className="call-tree-badge kind-recursive">recursive</span>}
        <span className="call-tree-line">L{node.line}</span>
      </div>
      {hasChildren && expanded && (
        <ul className="call-tree-list">
          {node.children.map((child, idx) => (
            <CallTreeNode key={`${child.name}-${child.line}-${idx}`} node={child} depth={depth + 1} />
          ))}
        </ul>
      )}
    </li>
  );
}

function DataFlowDiagram({ nodes, edges }) {
  if (nodes.length === 0) {
    return (
      <p className="viz-empty">
        No parameters, variable assignments, or output sinks detected for data flow mapping.
      </p>
    );
  }

  const columns = {
    source: nodes.filter((n) => n.kind === 'source'),
    transform: nodes.filter((n) => n.kind === 'transform'),
    sink: nodes.filter((n) => n.kind === 'sink'),
  };

  const colX = { source: 24, transform: 260, sink: 496 };
  const nodeWidth = 170;
  const nodeHeight = 38;
  const rowGap = 54;
  const maxRows = Math.max(
    columns.source.length,
    columns.transform.length,
    columns.sink.length,
    1
  );
  const svgHeight = Math.max(maxRows * rowGap + 56, 150);

  const positions = new Map();
  Object.entries(columns).forEach(([kind, list]) => {
    list.forEach((node, idx) => {
      positions.set(node.id, {
        x: colX[kind],
        y: 38 + idx * rowGap,
      });
    });
  });

  return (
    <div className="data-flow-container">
      <svg
        className="data-flow-svg"
        viewBox={`0 0 690 ${svgHeight}`}
        role="img"
        aria-label="Data flow diagram showing sources, transforms, and sinks"
      >
        <defs>
          <marker
            id="df-arrow"
            markerWidth="8"
            markerHeight="8"
            refX="7"
            refY="3.5"
            orient="auto"
          >
            <polygon points="0 0, 8 3.5, 0 7" fill="var(--accent, #58a6ff)" />
          </marker>
        </defs>

        <text x={colX.source} y={20} className="df-col-header">SOURCES</text>
        <text x={colX.transform} y={20} className="df-col-header">TRANSFORMS</text>
        <text x={colX.sink} y={20} className="df-col-header">SINKS</text>

        {edges.map((edge, idx) => {
          const fromPos = positions.get(edge.from);
          const toPos = positions.get(edge.to);
          if (!fromPos || !toPos) return null;

          const startX = fromPos.x + nodeWidth;
          const startY = fromPos.y + nodeHeight / 2;
          const endX = toPos.x;
          const endY = toPos.y + nodeHeight / 2;
          const midX = (startX + endX) / 2;
          const path = `M ${startX} ${startY} C ${midX} ${startY}, ${midX} ${endY}, ${endX} ${endY}`;

          return (
            <g key={`${edge.from}-${edge.to}-${idx}`}>
              <path
                d={path}
                fill="none"
                stroke="var(--accent, #58a6ff)"
                strokeWidth="1.6"
                strokeOpacity="0.7"
                markerEnd="url(#df-arrow)"
              />
            </g>
          );
        })}

        {nodes.map((node) => {
          const pos = positions.get(node.id);
          if (!pos) return null;
          return (
            <g key={node.id} transform={`translate(${pos.x}, ${pos.y})`}>
              <rect
                width={nodeWidth}
                height={nodeHeight}
                rx="6"
                className={`df-node df-node-${node.kind}`}
              />
              <text x="10" y="23" className="df-node-label">
                {node.label.length > 20 ? `${node.label.slice(0, 19)}…` : node.label}
              </text>
            </g>
          );
        })}
      </svg>

      {edges.length > 0 && (
        <ul className="df-edge-summary">
          {edges.map((edge, idx) => (
            <li key={idx}>
              <code>{edge.from.replace(/^(var|sink):/, '')}</code> →{' '}
              <code>{edge.to.replace(/^(var|sink):/, '')}</code>{' '}
              <span className="df-edge-meta">({edge.label})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function AnalysisVisualizations({ code, language = 'python', response }) {
  const [activeTab, setActiveTab] = useState('flame');
  const [selectedFrame, setSelectedFrame] = useState(null);

  const flameData = useMemo(
    () => buildFlameGraph(code, language, response),
    [code, language, response]
  );
  const callTree = useMemo(() => buildCallTree(code, language), [code, language]);
  const dataFlow = useMemo(() => buildDataFlow(code, language), [code, language]);

  if (!code || !code.trim()) {
    return null;
  }

  const levels = [];
  for (let d = 0; d <= flameData.maxDepth; d++) {
    levels.push(flameData.frames.filter((frame) => frame.depth === d));
  }

  const activeFrame = selectedFrame || flameData.frames[0];

  return (
    <div className="viz-section">
      <div className="viz-header">
        <h3>Advanced Visualizations</h3>
        <div className="viz-tabs" role="tablist" aria-label="Analysis visualization views">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              className={`viz-tab ${activeTab === tab.id ? 'active' : ''} transition-interactive`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {activeTab === 'flame' && (
        <div className="viz-panel" role="tabpanel" aria-label="Flame Graph">
          <div className="flame-chart">
            {levels.map((row, depth) => (
              <div className="flame-row" key={depth}>
                {row.map((frame) => (
                  <button
                    key={frame.id}
                    type="button"
                    className={`flame-frame cat-${frame.category} ${
                      activeFrame?.id === frame.id ? 'selected' : ''
                    } transition-interactive`}
                    style={{
                      left: `${frame.startPct}%`,
                      width: `${Math.max(frame.widthPct, 1)}%`,
                    }}
                    onClick={() => setSelectedFrame(frame)}
                    onMouseEnter={() => setSelectedFrame(frame)}
                    title={`${frame.name} (L${frame.startLine}-L${frame.endLine})`}
                  >
                    <span className="flame-label">{frame.name}</span>
                  </button>
                ))}
              </div>
            ))}
          </div>
          {activeFrame && (
            <div className="flame-inspector">
              <strong>{activeFrame.name}</strong>
              <span>
                Lines {activeFrame.startLine}–{activeFrame.endLine}
              </span>
              <span>Share: {activeFrame.widthPct.toFixed(1)}%</span>
              {activeFrame.issueCount > 0 && (
                <span className="flame-issue-badge">
                  {activeFrame.issueCount} issue(s)
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {activeTab === 'call-tree' && (
        <div className="viz-panel" role="tabpanel" aria-label="Call Tree">
          <ul className="call-tree-list">
            {callTree.map((node, idx) => (
              <CallTreeNode key={`${node.name}-${idx}`} node={node} />
            ))}
          </ul>
        </div>
      )}

      {activeTab === 'data-flow' && (
        <div className="viz-panel" role="tabpanel" aria-label="Data Flow Diagram">
          <DataFlowDiagram nodes={dataFlow.nodes} edges={dataFlow.edges} />
        </div>
      )}
    </div>
  );
}
