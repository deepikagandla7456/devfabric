"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("devfabricDesktop", {
  openFile: () => ipcRenderer.invoke("dialog:openFile"),
  saveReport: (report, filePath) => ipcRenderer.invoke("dialog:saveReport", { report, filePath }),
  analyzeOffline: (code, language) => ipcRenderer.invoke("analyzer:runOffline", { code, language }),
  getPlatformInfo: () => ipcRenderer.invoke("analyzer:getPlatformInfo"),
  copyText: (text) => ipcRenderer.invoke("clipboard:write", text),
  notify: (title, body) => ipcRenderer.invoke("notify:show", { title, body }),
  onMenuAction: (callback) => {
    const handler = (_event, action) => callback(action);
    ipcRenderer.on("menu:action", handler);
    return () => ipcRenderer.removeListener("menu:action", handler);
  },
});
