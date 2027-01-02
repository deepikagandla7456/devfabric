// Keep startup discovery separate from analysis expectations in dashboard tests.
export function withHealthResponse(mock) {
  return new Proxy(mock, {
    apply(target, context, args) {
      if (args[0] === '/api/health') {
        return Promise.resolve({ ok: true, json: async () => ({ auth_required: false }) });
      }
      return Reflect.apply(target, context, args);
    },
  });
}
