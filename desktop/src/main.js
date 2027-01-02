"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {
  app,
  BrowserWindow,
  Menu,
  Notification,
  Tray,
  clipboard,
  dialog,
  ipcMain,
  nativeImage,
} = require("electron");

const { analyzeCode, detectLanguage, formatReportMarkdown } = require("./offlineAnalyzer");

let mainWindow = null;
let tray = null;

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 760,
    minWidth: 820,
    minHeight: 540,
    title: "DevFabric Desktop",
    backgroundColor: "#0f172a",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.loadFile(path.join(__dirname, "renderer", "index.html"));
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function sendMenuAction(action) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("menu:action", action);
  }
}

function buildAppMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac
      ? [
          {
            label: app.name,
            submenu: [{ role: "about" }, { type: "separator" }, { role: "quit" }],
          },
        ]
      : []),
    {
      label: "File",
      submenu: [
        {
          label: "Open File…",
          accelerator: "CmdOrCtrl+O",
          click: () => sendMenuAction("open-file"),
        },
        {
          label: "Run Offline Analysis",
          accelerator: "CmdOrCtrl+Enter",
          click: () => sendMenuAction("analyze"),
        },
        {
          label: "Save Report…",
          accelerator: "CmdOrCtrl+S",
          click: () => sendMenuAction("save-report"),
        },
        { type: "separator" },
        isMac ? { role: "close" } : { role: "quit" },
      ],
    },
    { role: "editMenu" },
    { role: "viewMenu" },
    {
      label: "Help",
      submenu: [
        {
          label: "About DevFabric Desktop",
          click: () => {
            dialog.showMessageBox(mainWindow, {
              type: "info",
              title: "About DevFabric Desktop",
              message: `DevFabric Desktop v${app.getVersion()}`,
              detail: "Offline-capable cross-platform code analysis for Windows, macOS, and Linux.",
            });
          },
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function createTray() {
  const icon = nativeImage.createEmpty();
  tray = new Tray(icon);
  tray.setToolTip("DevFabric Desktop (Offline Ready)");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      {
        label: "Show DevFabric",
        click: () => {
          if (mainWindow) {
            mainWindow.show();
            mainWindow.focus();
          } else {
            createMainWindow();
          }
        },
      },
      { type: "separator" },
      { label: "Quit", click: () => app.quit() },
    ])
  );
}

function registerIpcHandlers() {
  ipcMain.handle("dialog:openFile", async () => {
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "Open Source File for Offline Analysis",
      properties: ["openFile"],
      filters: [
        {
          name: "Source Files",
          extensions: ["py", "js", "jsx", "mjs", "cjs", "ts", "tsx", "java", "cpp", "cc", "go"],
        },
        { name: "All Files", extensions: ["*"] },
      ],
    });
    if (result.canceled || result.filePaths.length === 0) {
      return null;
    }
    const filePath = result.filePaths[0];
    const content = fs.readFileSync(filePath, "utf-8");
    return {
      filePath,
      fileName: path.basename(filePath),
      language: detectLanguage(filePath),
      content,
    };
  });

  ipcMain.handle("dialog:saveReport", async (_event, { report, filePath }) => {
    if (!report) {
      return { saved: false };
    }
    const result = await dialog.showSaveDialog(mainWindow, {
      title: "Save Analysis Report",
      defaultPath: "devfabric-report.md",
      filters: [
        { name: "Markdown", extensions: ["md"] },
        { name: "JSON", extensions: ["json"] },
      ],
    });
    if (result.canceled || !result.filePath) {
      return { saved: false };
    }
    const outPath = result.filePath;
    const content = outPath.toLowerCase().endsWith(".json")
      ? JSON.stringify(report, null, 2)
      : formatReportMarkdown(report, filePath);
    fs.writeFileSync(outPath, content, "utf-8");
    return { saved: true, path: outPath };
  });

  ipcMain.handle("analyzer:runOffline", (_event, { code, language }) => {
    return analyzeCode(code, language);
  });

  ipcMain.handle("analyzer:getPlatformInfo", () => {
    return {
      appVersion: app.getVersion(),
      platform: process.platform,
      arch: process.arch,
      osRelease: os.release(),
      mode: "offline",
    };
  });

  ipcMain.handle("clipboard:write", (_event, text) => {
    clipboard.writeText(String(text || ""));
    return true;
  });

  ipcMain.handle("notify:show", (_event, { title, body }) => {
    if (Notification.isSupported()) {
      new Notification({ title: String(title || "DevFabric"), body: String(body || "") }).show();
    }
    return true;
  });
}

app.whenReady().then(() => {
  registerIpcHandlers();
  buildAppMenu();
  createMainWindow();
  try {
    createTray();
  } catch {
    // Headless Linux environments may not expose a system tray.
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
