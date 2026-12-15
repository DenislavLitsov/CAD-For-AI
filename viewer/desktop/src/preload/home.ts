// Exposed exclusively to our packaged project picker, never to the engine or a model page.
import { contextBridge, ipcRenderer } from "electron";
contextBridge.exposeInMainWorld("cadforaiDesktop", {
  run: (action: string, value = "") => ipcRenderer.invoke("cad:home", action, value),
  listen: (notify: (kind: string, text: string) => void) => {
    ipcRenderer.on("cad:notice", (_event, kind: string, text: string) => notify(kind, text));
  },
});
