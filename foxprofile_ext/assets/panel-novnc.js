// The parent owns the authenticated session. noVNC owns the controls and canvas.
import UI from "./novnc/app/ui.js";

const clipboard = document.getElementById("noVNC_clipboard_text");
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
clipboard.spellcheck = false;
clipboard.autocomplete = "off";
UI.clipboardSend = () => {
  if (!UI.connected || !UI.rfb || UI.rfb.viewOnly) return;
  const bytes = encoder.encode(clipboard.value);
  if (bytes.length > 262144 || bytes.includes(0)) {
    UI.showStatus("Clipboard limit: 256 KiB of text without null characters.", "error");
    return;
  }
  UI.rfb.clipboardPasteFrom(Array.from(bytes, byte => String.fromCharCode(byte)).join(""));
};
UI.clipboardReceive = event => {
  if (!UI.connected || !UI.rfb || UI.rfb.viewOnly) return;
  try {
    clipboard.value = decoder.decode(Uint8Array.from(event.detail.text, ch => ch.charCodeAt(0)));
  } catch {
    clipboard.value = "";
    UI.showStatus("Invalid UTF-8 clipboard text.", "error");
  }
};
// Paste immediately, including when the user keeps the clipboard panel open.
clipboard.addEventListener("input", event => {
  if (event.inputType === "insertFromPaste") UI.clipboardSend();
});

window.startManual = async (path, active, connected, ended, failed) => {
  if (window === window.parent || !active()) return;
  const finished = UI.connectFinished;
  UI.connectFinished = event => {
    if (!active()) { UI.rfb.disconnect(); return; }
    finished(event);
    clearTimeout(UI.closeControlbarTimeout);
    UI.openControlbar();
    connected();
  };
  UI.securityFailed = failed;
  // FoxProfile closes the lease on disconnect. The parent must request a fresh path.
  UI.disconnectFinished = () => {
    const retry = UI.connected && !UI.inhibitReconnect && UI.getSetting("reconnect");
    const delay = Number(UI.getSetting("reconnect_delay"));
    ended(retry ? Math.max(0, Number.isFinite(delay) ? delay : 5000) : null);
  };
  UI.updateBeforeUnload = () => {};
  await UI.start({ settings: {
    defaults: { resize: "scale", reconnect: true },
    mandatory: { host: "", port: 0, path, password: "", repeaterID: "",
      encrypt: location.protocol === "https:", autoconnect: false, logging: "warn" },
  } });
  if (!active()) return;
  UI.connect();
  if (!UI.rfb) throw new Error("noVNC connection failed");
  return UI.rfb;
};
window.frameElement?.dispatchEvent(new Event("manualready"));
