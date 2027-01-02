# DevFabric Desktop Application

The `desktop/` directory contains a cross-platform **Electron** desktop application for **Windows**, **macOS**, and **Linux** with built-in **offline code analysis** and native platform integrations.

## Features

- **100% offline analysis** (`desktop/src/offlineAnalyzer.js`): analyzes Python, JavaScript, TypeScript, and common source markers (`TODO`, `FIXME`, `BUG`, `HACK`, `SECURITY`) locally without internet access or a running backend.
- **Native integrations** (`desktop/src/main.js`, `desktop/src/preload.js`):
  - Native file open/save dialogs (export reports as Markdown or JSON).
  - Native application menu & keyboard shortcuts (`Ctrl/Cmd+O`, `Ctrl/Cmd+Enter`, `Ctrl/Cmd+S`).
  - System tray integration (gracefully skipped on headless Linux).
  - Native OS notifications and clipboard support.
- **Security defaults**: `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, strict Content-Security-Policy.

## Development & testing

```bash
cd desktop
npm install
npm test        # runs Node unit tests for the offline analyzer
npm start       # launches the Electron desktop app
```

## Packaging

```bash
cd desktop
npm run dist:win    # NSIS installer + portable .exe
npm run dist:mac    # DMG + ZIP
npm run dist:linux  # AppImage + .deb
```
