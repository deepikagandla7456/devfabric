/**
 * Framework-agnostic WebSocket client for real-time IDE code analysis.
 *
 * Handles debounced document updates, monotonic version tracking,
 * cancellation, and stale-response suppression so older results never
 * overwrite newer edits.
 */

class RealtimeIdeClient {
  /**
   * @param {object} options
   * @param {string} [options.url]
   * @param {number} [options.debounceMs]
   * @param {string} [options.operation]
   * @param {(url: string) => any} [options.webSocketFactory]
   * @param {(result: object) => void} [options.onDiagnostics]
   * @param {(error: Error) => void} [options.onError]
   */
  constructor(options = {}) {
    this.url = options.url || 'ws://127.0.0.1:8000/api/ws/ide-analyze';
    this.debounceMs = typeof options.debounceMs === 'number' ? options.debounceMs : 50;
    this.operation = options.operation || 'debug';
    this.webSocketFactory = options.webSocketFactory || ((u) => new WebSocket(u));
    this.onDiagnostics = options.onDiagnostics || (() => {});
    this.onError = options.onError || (() => {});

    this._ws = null;
    this._connectPromise = null;
    this._timers = new Map();
    this._latestVersions = new Map();
    this._requestSeq = 0;
  }

  /**
   * Ensure an open WebSocket connection is available.
   * @returns {Promise<any>}
   */
  connect() {
    if (this._ws && this._ws.readyState === 1) {
      return Promise.resolve(this._ws);
    }
    if (this._connectPromise) {
      return this._connectPromise;
    }

    this._connectPromise = new Promise((resolve, reject) => {
      let settled = false;
      const ws = this.webSocketFactory(this.url);
      this._ws = ws;

      const onOpen = () => {
        if (!settled) {
          settled = true;
          this._connectPromise = null;
          resolve(ws);
        }
      };

      const onMessage = (event) => {
        try {
          const raw = typeof event.data === 'string' ? event.data : String(event.data || '');
          const frame = JSON.parse(raw);
          this._handleFrame(frame);
        } catch (err) {
          this.onError(err);
        }
      };

      const onError = (err) => {
        const errorObj = err instanceof Error ? err : new Error(String(err?.message || 'WebSocket error'));
        if (!settled) {
          settled = true;
          this._connectPromise = null;
          reject(errorObj);
        }
        this.onError(errorObj);
      };

      const onClose = () => {
        if (this._ws === ws) {
          this._ws = null;
        }
        this._connectPromise = null;
      };

      if (typeof ws.addEventListener === 'function') {
        ws.addEventListener('open', onOpen);
        ws.addEventListener('message', onMessage);
        ws.addEventListener('error', onError);
        ws.addEventListener('close', onClose);
      } else {
        ws.onopen = onOpen;
        ws.onmessage = onMessage;
        ws.onerror = onError;
        ws.onclose = onClose;
      }

      if (ws.readyState === 1) {
        onOpen();
      }
    });

    return this._connectPromise;
  }

  /**
   * Schedule a debounced real-time analysis update for a document.
   * @param {{ uri: string, code: string, language: string, version: number, operation?: string }} doc
   */
  scheduleAnalysis(doc) {
    const { uri, code, language, version } = doc;
    const prevVersion = this._latestVersions.get(uri) ?? -1;
    if (version < prevVersion) {
      return;
    }
    this._latestVersions.set(uri, version);

    const existingTimer = this._timers.get(uri);
    if (existingTimer) {
      clearTimeout(existingTimer);
    }

    const run = async () => {
      this._timers.delete(uri);
      if ((this._latestVersions.get(uri) ?? -1) > version) {
        return;
      }
      await this.sendImmediate({ uri, code, language, version, operation: doc.operation });
    };

    if (this.debounceMs <= 0) {
      return run();
    }

    const timer = setTimeout(run, this.debounceMs);
    this._timers.set(uri, timer);
    return undefined;
  }

  /**
   * Send an analysis frame immediately over the persistent WebSocket.
   * @param {{ uri: string, code: string, language: string, version: number, operation?: string }} doc
   */
  async sendImmediate(doc) {
    const { uri, code, language, version } = doc;
    const latest = this._latestVersions.get(uri) ?? -1;
    if (version < latest) {
      return null;
    }
    this._latestVersions.set(uri, version);

    const ws = await this.connect();
    const requestId = `req-${++this._requestSeq}`;
    ws.send(
      JSON.stringify({
        request_id: requestId,
        version,
        uri,
        code,
        language,
        operation: doc.operation || this.operation,
        local_only: true,
      })
    );
    return requestId;
  }

  /**
   * Cancel any pending debounced update for a document URI.
   * @param {string} uri
   */
  cancel(uri) {
    const timer = this._timers.get(uri);
    if (timer) {
      clearTimeout(timer);
      this._timers.delete(uri);
    }
    const nextVersion = (this._latestVersions.get(uri) ?? 0) + 1;
    this._latestVersions.set(uri, nextVersion);

    if (this._ws && this._ws.readyState === 1) {
      this._ws.send(
        JSON.stringify({
          type: 'cancel',
          uri,
          version: nextVersion,
          request_id: `cancel-${++this._requestSeq}`,
        })
      );
    }
  }

  _handleFrame(frame) {
    if (!frame || typeof frame !== 'object') {
      return;
    }
    if (frame.type === 'result') {
      const latestVersion = this._latestVersions.get(frame.uri) ?? -1;
      if (typeof frame.version === 'number' && frame.version < latestVersion) {
        // Drop stale response so older analysis never overwrites newer edits.
        return;
      }
      this.onDiagnostics(frame);
    } else if (frame.type === 'error') {
      this.onError(new Error(frame.message || 'Real-time analysis error'));
    }
  }

  dispose() {
    for (const timer of this._timers.values()) {
      clearTimeout(timer);
    }
    this._timers.clear();
    if (this._ws && typeof this._ws.close === 'function') {
      this._ws.close();
    }
    this._ws = null;
    this._connectPromise = null;
  }
}

module.exports = { RealtimeIdeClient };
