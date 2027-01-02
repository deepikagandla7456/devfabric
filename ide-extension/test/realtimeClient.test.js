const test = require('node:test');
const assert = require('node:assert/strict');
const { RealtimeIdeClient } = require('../src/realtimeClient');

class MockWebSocket {
  constructor() {
    this.readyState = 1;
    this.sent = [];
    this.listeners = new Map();
  }

  addEventListener(event, cb) {
    const list = this.listeners.get(event) || [];
    list.push(cb);
    this.listeners.set(event, list);
  }

  emit(event, payload) {
    for (const cb of this.listeners.get(event) || []) {
      cb(payload);
    }
  }

  send(raw) {
    this.sent.push(JSON.parse(raw));
  }

  close() {
    this.readyState = 3;
    this.emit('close', {});
  }
}

test('debounces rapid edits and only dispatches latest version', async () => {
  const ws = new MockWebSocket();
  const received = [];

  const client = new RealtimeIdeClient({
    debounceMs: 25,
    webSocketFactory: () => ws,
    onDiagnostics: (frame) => received.push(frame),
  });

  client.scheduleAnalysis({ uri: 'file:///a.py', code: 'x = 1', language: 'python', version: 1 });
  client.scheduleAnalysis({ uri: 'file:///a.py', code: 'x = 2', language: 'python', version: 2 });
  client.scheduleAnalysis({ uri: 'file:///a.py', code: 'def f(): pass', language: 'python', version: 3 });

  await new Promise((r) => setTimeout(r, 60));

  assert.equal(ws.sent.length, 1);
  assert.equal(ws.sent[0].version, 3);
  assert.equal(ws.sent[0].code, 'def f(): pass');

  ws.emit('message', {
    data: JSON.stringify({
      type: 'result',
      uri: 'file:///a.py',
      version: 3,
      diagnostics: [],
      latency_ms: 4.2,
    }),
  });

  assert.equal(received.length, 1);
  assert.equal(received[0].version, 3);
  client.dispose();
});

test('suppresses stale out-of-order responses', async () => {
  const ws = new MockWebSocket();
  const received = [];

  const client = new RealtimeIdeClient({
    debounceMs: 0,
    webSocketFactory: () => ws,
    onDiagnostics: (frame) => received.push(frame),
  });

  await client.sendImmediate({ uri: 'file:///b.ts', code: 'const a = 1', language: 'typescript', version: 1 });
  await client.sendImmediate({ uri: 'file:///b.ts', code: 'const a = 2', language: 'typescript', version: 2 });

  // Older version=1 arrives late -> must be dropped
  ws.emit('message', {
    data: JSON.stringify({
      type: 'result',
      uri: 'file:///b.ts',
      version: 1,
      diagnostics: [{ severity: 'warning', message: 'stale' }],
    }),
  });
  assert.equal(received.length, 0);

  // Newer version=2 arrives -> accepted
  ws.emit('message', {
    data: JSON.stringify({
      type: 'result',
      uri: 'file:///b.ts',
      version: 2,
      diagnostics: [{ severity: 'info', message: 'fresh' }],
    }),
  });
  assert.equal(received.length, 1);
  assert.equal(received[0].diagnostics[0].message, 'fresh');
  client.dispose();
});

test('cancel() suppresses pending debounced work and notifies server', async () => {
  const ws = new MockWebSocket();
  const client = new RealtimeIdeClient({
    debounceMs: 40,
    webSocketFactory: () => ws,
  });

  await client.connect();
  client.scheduleAnalysis({ uri: 'file:///c.js', code: 'if (x == 1) {}', language: 'javascript', version: 1 });
  client.cancel('file:///c.js');

  await new Promise((r) => setTimeout(r, 70));
  assert.equal(ws.sent.length, 1);
  assert.equal(ws.sent[0].type, 'cancel');
  client.dispose();
});
