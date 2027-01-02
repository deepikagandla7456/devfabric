/**
 * Builds structured data for Flame Graphs, Call Trees, and Data Flow Diagrams
 * from analyzed source code and optional backend findings.
 */

const BUILTIN_CALLS = new Set([
  'if',
  'for',
  'while',
  'switch',
  'catch',
  'return',
  'typeof',
  'await',
  'new',
  'def',
  'class',
  'function',
]);

function extractFunctions(lines, language) {
  const isPython = language === 'python';
  const functions = [];

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith('#') || trimmed.startsWith('//')) {
      continue;
    }

    const indent = raw.search(/\S|$/);
    let match = null;
    let name = null;
    let params = [];

    if (isPython) {
      match = trimmed.match(/^(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)/);
      if (match) {
        name = match[1];
        params = parseParamList(match[2]);
      }
    } else {
      match =
        trimmed.match(/^(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)/) ||
        trimmed.match(
          /^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>/
        );
      if (match) {
        name = match[1];
        params = parseParamList(match[2]);
      }
    }

    if (name) {
      functions.push({
        name,
        params,
        startLine: i + 1,
        endLine: lines.length,
        indent,
      });
    }
  }

  for (let idx = 0; idx < functions.length; idx++) {
    const current = functions[idx];
    if (isPython) {
      for (let j = current.startLine; j < lines.length; j++) {
        const line = lines[j];
        if (!line.trim()) continue;
        const indent = line.search(/\S|$/);
        if (indent <= current.indent && j + 1 > current.startLine) {
          current.endLine = j;
          break;
        }
      }
    } else if (idx + 1 < functions.length) {
      current.endLine = functions[idx + 1].startLine - 1;
    }
  }

  return functions;
}

function parseParamList(rawParams) {
  if (!rawParams || !rawParams.trim()) return [];
  return rawParams
    .split(',')
    .map((p) => p.trim().split(/[:=]/)[0].trim())
    .filter((p) => p && p !== 'self' && p !== 'cls');
}

function extractCallsInRange(lines, startLine, endLine) {
  const calls = [];
  const callRegex = /\b([A-Za-z_$][\w$]*)\s*\(/g;

  for (let lineNum = startLine; lineNum <= endLine && lineNum <= lines.length; lineNum++) {
    const line = lines[lineNum - 1];
    const trimmed = line.trim();
    if (
      !trimmed ||
      trimmed.startsWith('#') ||
      trimmed.startsWith('//') ||
      /^(?:async\s+)?(?:def|function)\s+/.test(trimmed)
    ) {
      continue;
    }

    let match;
    while ((match = callRegex.exec(line)) !== null) {
      const callee = match[1];
      if (!BUILTIN_CALLS.has(callee)) {
        calls.push({ name: callee, line: lineNum });
      }
    }
  }

  return calls;
}

function countIssuesInRange(details, startLine, endLine) {
  if (!Array.isArray(details)) return 0;
  return details.filter(
    (item) => typeof item?.line === 'number' && item.line >= startLine && item.line <= endLine
  ).length;
}

/**
 * Build hierarchical flame graph frames for the submitted code.
 */
export function buildFlameGraph(code, language = 'python', response = null) {
  const lines = (code || '').split(/\r?\n/);
  const totalLines = Math.max(lines.length, 1);
  const details = Array.isArray(response?.details) ? response.details : [];
  const functions = extractFunctions(lines, language);

  const rootIssues = countIssuesInRange(details, 1, totalLines);
  const frames = [
    {
      id: 'root',
      name: '<module>',
      depth: 0,
      startPct: 0,
      widthPct: 100,
      startLine: 1,
      endLine: totalLines,
      weight: totalLines,
      issueCount: rootIssues,
      category: 'module',
    },
  ];

  if (functions.length === 0) {
    const calls = extractCallsInRange(lines, 1, totalLines);
    const sliceWidth = calls.length > 0 ? 100 / Math.min(calls.length, 6) : 100;
    calls.slice(0, 6).forEach((call, idx) => {
      frames.push({
        id: `call-${idx}`,
        name: `${call.name}()`,
        depth: 1,
        startPct: idx * sliceWidth,
        widthPct: sliceWidth,
        startLine: call.line,
        endLine: call.line,
        weight: 1,
        issueCount: countIssuesInRange(details, call.line, call.line),
        category: 'call',
      });
    });
    return { frames, maxDepth: calls.length > 0 ? 1 : 0 };
  }

  const fnWeights = functions.map((fn) => {
    const span = Math.max(fn.endLine - fn.startLine + 1, 1);
    const calls = extractCallsInRange(lines, fn.startLine, fn.endLine);
    return { fn, calls, weight: span + calls.length };
  });

  const totalWeight = fnWeights.reduce((sum, item) => sum + item.weight, 0) || 1;
  let cursorPct = 0;
  let maxDepth = 1;

  fnWeights.forEach(({ fn, calls, weight }, fnIdx) => {
    const widthPct = (weight / totalWeight) * 100;
    const issueCount = countIssuesInRange(details, fn.startLine, fn.endLine);

    frames.push({
      id: `fn-${fnIdx}`,
      name: `${fn.name}()`,
      depth: 1,
      startPct: cursorPct,
      widthPct,
      startLine: fn.startLine,
      endLine: fn.endLine,
      weight,
      issueCount,
      category: issueCount > 0 ? 'issue' : 'function',
    });

    if (calls.length > 0) {
      maxDepth = Math.max(maxDepth, 2);
      const visibleCalls = calls.slice(0, 5);
      const callWidth = widthPct / visibleCalls.length;
      visibleCalls.forEach((call, callIdx) => {
        const callIssues = countIssuesInRange(details, call.line, call.line);
        frames.push({
          id: `fn-${fnIdx}-call-${callIdx}`,
          name: `${call.name}()`,
          depth: 2,
          startPct: cursorPct + callIdx * callWidth,
          widthPct: callWidth,
          startLine: call.line,
          endLine: call.line,
          weight: 1,
          issueCount: callIssues,
          category: callIssues > 0 ? 'issue' : 'call',
        });
      });
    }

    cursorPct += widthPct;
  });

  return { frames, maxDepth };
}

/**
 * Build a call tree showing caller -> callee relationships.
 */
export function buildCallTree(code, language = 'python') {
  const lines = (code || '').split(/\r?\n/);
  const functions = extractFunctions(lines, language);
  const definedNames = new Set(functions.map((f) => f.name));
  const fnMap = new Map();

  functions.forEach((fn) => {
    const calls = extractCallsInRange(lines, fn.startLine, fn.endLine);
    fnMap.set(fn.name, { fn, calls });
  });

  const calledInternal = new Set();
  fnMap.forEach(({ fn, calls }) => {
    calls.forEach((c) => {
      if (definedNames.has(c.name) && c.name !== fn.name) {
        calledInternal.add(c.name);
      }
    });
  });

  const buildNode = (name, line, ancestors) => {
    const entry = fnMap.get(name);
    if (!entry) {
      return {
        name,
        line,
        kind: 'external',
        recursive: false,
        children: [],
      };
    }

    if (ancestors.has(name)) {
      return {
        name,
        line,
        kind: 'internal',
        recursive: true,
        children: [],
      };
    }

    const nextAncestors = new Set(ancestors);
    nextAncestors.add(name);

    const seenChildren = new Set();
    const children = [];
    for (const call of entry.calls) {
      const key = `${call.name}:${call.line}`;
      if (seenChildren.has(key)) continue;
      seenChildren.add(key);
      children.push(buildNode(call.name, call.line, nextAncestors));
    }

    return {
      name,
      line: entry.fn.startLine,
      kind: 'internal',
      recursive: false,
      children,
    };
  };

  if (functions.length === 0) {
    const topCalls = extractCallsInRange(lines, 1, lines.length);
    return [
      {
        name: '<module>',
        line: 1,
        kind: 'module',
        recursive: false,
        children: topCalls.slice(0, 12).map((c) => ({
          name: c.name,
          line: c.line,
          kind: 'external',
          recursive: false,
          children: [],
        })),
      },
    ];
  }

  const roots = functions.filter((f) => !calledInternal.has(f.name));
  const rootList = roots.length > 0 ? roots : [functions[0]];
  return rootList.map((root) => buildNode(root.name, root.startLine, new Set()));
}

/**
 * Build a data flow diagram (sources -> transforms -> sinks) from variable
 * assignments, function parameters, and output/sink statements.
 */
export function buildDataFlow(code, language = 'python') {
  const lines = (code || '').split(/\r?\n/);
  const functions = extractFunctions(lines, language);
  const nodes = [];
  const edges = [];
  const nodeIds = new Set();

  const addNode = (id, label, kind, line) => {
    if (!nodeIds.has(id)) {
      nodeIds.add(id);
      nodes.push({ id, label, kind, line });
    }
  };

  // Sources from function parameters
  functions.forEach((fn) => {
    fn.params.forEach((param) => {
      addNode(`var:${param}`, param, 'source', fn.startLine);
    });
  });

  // Transforms from variable assignments
  const assignRegex =
    language === 'python'
      ? /^\s*([A-Za-z_]\w*)\s*=\s*(.+)$/
      : /^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(.+)$|^\s*([A-Za-z_$][\w$]*)\s*=\s*(.+)$/;

  lines.forEach((raw, idx) => {
    const lineNum = idx + 1;
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith('#') || trimmed.startsWith('//')) return;

    const assignMatch = raw.match(assignRegex);
    if (assignMatch && !trimmed.startsWith('def ') && !trimmed.startsWith('function ')) {
      const target = assignMatch[1] || assignMatch[3];
      const expr = assignMatch[2] || assignMatch[4] || '';
      if (target && !expr.startsWith('=')) {
        const targetId = `var:${target}`;
        addNode(targetId, target, 'transform', lineNum);

        const refs = expr.match(/\b[A-Za-z_$][\w$]*\b/g) || [];
        refs.forEach((ref) => {
          if (ref !== target && nodeIds.has(`var:${ref}`)) {
            edges.push({
              from: `var:${ref}`,
              to: targetId,
              label: `L${lineNum}`,
              line: lineNum,
            });
          }
        });
      }
    }

    // Sinks: return, print, console.log, eval
    const returnMatch = trimmed.match(/^return\s+(.+?);?$/);
    if (returnMatch) {
      const sinkId = `sink:return:${lineNum}`;
      addNode(sinkId, `return (L${lineNum})`, 'sink', lineNum);
      const refs = returnMatch[1].match(/\b[A-Za-z_$][\w$]*\b/g) || [];
      refs.forEach((ref) => {
        if (nodeIds.has(`var:${ref}`)) {
          edges.push({ from: `var:${ref}`, to: sinkId, label: 'returns', line: lineNum });
        }
      });
    }

    const ioMatch = trimmed.match(/\b(print|console\.log|eval)\s*\((.+)\)/);
    if (ioMatch) {
      const sinkName = ioMatch[1];
      const sinkId = `sink:${sinkName}:${lineNum}`;
      addNode(sinkId, `${sinkName}() (L${lineNum})`, 'sink', lineNum);
      const refs = ioMatch[2].match(/\b[A-Za-z_$][\w$]*\b/g) || [];
      refs.forEach((ref) => {
        if (nodeIds.has(`var:${ref}`)) {
          edges.push({ from: `var:${ref}`, to: sinkId, label: sinkName, line: lineNum });
        }
      });
    }
  });

  return { nodes, edges };
}
