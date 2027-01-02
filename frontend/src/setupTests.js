import '@testing-library/jest-dom';

// Browser APIs missing from jsdom, used by the responsive navigation and dialogs.
Object.defineProperty(window, 'matchMedia', { writable: true, value: query => ({
  matches: false, media: query, addEventListener() {}, removeEventListener() {},
}) });
HTMLDialogElement.prototype.showModal = function () { this.open = true; };
HTMLDialogElement.prototype.close = function () { this.open = false; };

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('devfabric.quick-start.dismissed', 'true');
  sessionStorage.clear();
  global.fetch = jest.fn().mockResolvedValue({ ok: true, json: async () => ({ auth_required: false }) });
});
