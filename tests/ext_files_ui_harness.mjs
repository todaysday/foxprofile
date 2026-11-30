import assert from "node:assert/strict";
import fs from "node:fs";

class Element {
  constructor(tag, props = {}) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    this.attributes = {};
    this._connected = false;
    this._text = "";
    this.className = "";
    this.classList = {
      add: (...names) => this.changeClasses(names, true),
      remove: (...names) => this.changeClasses(names, false),
      toggle: (name, force) => {
        const has = this.className.split(/\s+/).includes(name);
        const next = force === undefined ? !has : Boolean(force);
        this.changeClasses([name], next);
        return next;
      },
      contains: (name) => this.className.split(/\s+/).includes(name),
    };
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") this.className = value;
      else if (key.startsWith("on")) this.addEventListener(key.slice(2), value);
      else if (value !== undefined && value !== null && value !== false) this.setAttribute(key, value);
    }
  }

  get isConnected() { return this._connected; }
  get lastElementChild() { return [...this.children].reverse().find((child) => child instanceof Element) || null; }
  get textContent() { return this._text + this.children.map((child) => child instanceof Element ? child.textContent : child).join(""); }
  set textContent(value) { this.replaceChildren(String(value)); }

  setAttribute(name, value) {
    const text = value === true ? "" : String(value);
    this.attributes[name] = text;
    if (name === "class") this.className = text;
    else this[name] = value === "" && name === "disabled" ? true : value;
  }

  append(...children) {
    for (const child of children) {
      if (child === null || child === undefined || child === false) continue;
      if (child instanceof Element) {
        child.parentNode = this;
        child.markConnected(this.isConnected);
      }
      this.children.push(child instanceof Element ? child : String(child));
    }
  }

  replaceChildren(...children) {
    for (const child of this.children) if (child instanceof Element) child.markConnected(false);
    this.children = [];
    this._text = "";
    this.append(...children);
  }

  addEventListener(name, callback) { this.listeners[name] = callback; }
  click() { if (!this.disabled) this.dispatch("click"); }
  dispatch(name, extra = {}) {
    const event = {
      target: this,
      currentTarget: this,
      defaultPrevented: false,
      propagationStopped: false,
      ...extra,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { this.propagationStopped = true; },
    };
    const bubbles = extra.bubbles ?? name === "drop";
    let target = this;
    do {
      event.currentTarget = target;
      target.listeners[name]?.(event);
      if (!bubbles || event.propagationStopped) break;
      target = target.parentNode;
    } while (target);
    return event;
  }

  after(element) {
    if (!this.parentNode) return;
    const siblings = this.parentNode.children;
    const index = siblings.indexOf(this);
    element.parentNode = this.parentNode;
    element.markConnected(this.parentNode.isConnected);
    siblings.splice(index + 1, 0, element);
  }

  remove() {
    if (!this.parentNode) return;
    const siblings = this.parentNode.children;
    siblings.splice(siblings.indexOf(this), 1);
    this.parentNode = null;
    this.markConnected(false);
  }

  markConnected(value) {
    this._connected = value;
    for (const child of this.children) if (child instanceof Element) child.markConnected(value);
  }

  changeClasses(names, add) {
    const current = new Set(this.className.split(/\s+/).filter(Boolean));
    for (const name of names) add ? current.add(name) : current.delete(name);
    this.className = [...current].join(" ");
  }
}

const strings = { en: {}, vi: {} };
strings.en.close = "Close";
strings.vi.close = "Đóng";
const document = {
  body: new Element("body"),
  documentElement: { lang: "en" },
};
globalThis.document = document;
document.body.markConnected(true);
const modalRoot = new Element("div");
const viewerBar = new Element("div");
document.body.append(viewerBar, modalRoot);
const newTabButton = new Element("button");
viewerBar.append(newTabButton);
const controls = { "modal-root": modalRoot, "v-newtab": newTabButton };
const profile = { profile_id: "profile-a", name: "Fixture A", state: "running" };
const requests = [];
const confirmations = [];
let staleRefresh = false;
let pendingList = null;
let pendingUpload = null;
let requestErrorCode = null;
let listedItems = null;
let pageDropCount = 0;
document.body.addEventListener("drop", () => { pageDropCount++; });

function h(tag, props = {}, ...children) {
  const element = new Element(tag, props);
  element.append(...children.flat());
  return element;
}

function findAll(root, predicate) {
  const found = [];
  const visit = (node) => {
    if (!(node instanceof Element)) return;
    if (predicate(node)) found.push(node);
    for (const child of node.children) visit(child);
  };
  visit(root);
  return found;
}

function modal(build, options = {}) {
  const overlay = new Element("div", { class: "modal-bg" });
  const close = () => overlay.remove();
  overlay.dismiss = () => options.onDismiss ? options.onDismiss() : close();
  const box = build(close);
  box.classList.add("modal");
  overlay.append(box);
  modalRoot.append(overlay);
  return close;
}

function t(key, vars = {}) {
  const value = strings[document.documentElement.lang]?.[key] || strings.en[key] || key;
  return value.replace(/\{(\w+)\}/g, (_, name) => name in vars ? vars[name] : `{${name}}`);
}

const ctx = {
  $: (id) => controls[id], h, t, strings,
  profile: () => profile,
  scopedRequest: () => async (method, path, body, options = {}) => {
    requests.push({ method, path, body, options });
    if (method === "GET" && path.includes("?run_scope=") && staleRefresh) {
      const error = new Error("This profile run changed.");
      error.code = "stale_run";
      throw error;
    }
    if (method === "POST" && requestErrorCode) {
      const error = new Error("/private/worker/path must not be shown");
      error.code = requestErrorCode;
      throw error;
    }
    if (method === "POST" && pendingUpload) return pendingUpload.promise;
    if (method === "GET" && path.endsWith("/files") && !path.includes("?run_scope=") && pendingList) return pendingList.promise;
    if (method === "GET") return {
      run_scope: "scope:run/1",
      items: listedItems || [{ name: "<img src=x onerror=alert(1)>.txt", size_bytes: 3, modified_at: "2026-11-28T12:00:00Z", entry_version: "entry-1" }],
      limits: { max_upload_bytes: 100, max_profile_upload_bytes: 256, max_download_bytes: 512, max_master_staging_bytes: 1024, max_transfers: 4, max_uploads_per_profile: 1 },
    };
    if (method === "POST") return { name: "raw.bin", size_bytes: body.size || body.length || 4, modified_at: "2026-11-29T12:00:00Z", entry_version: "entry-2" };
    return "";
  },
  modal,
  modalHead: (title, subtitle, close) => h("div", { class: "modal-head" },
    h("div", {}, h("h2", {}, title), subtitle ? h("p", {}, subtitle) : null),
    h("button", { class: "icon-btn", onclick: close }, "Close")),
  confirmDialog: async (...args) => { confirmations.push(args); return true; },
  toast() {},
};

const source = fs.readFileSync(process.argv[2], "utf8");
const moduleUrl = `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const { createFilesPanel, FILES_ERROR_KEYS } = await import(moduleUrl);
// Execute the production translator/request helper with only transport and UI dependencies stubbed.
const panelSource = fs.readFileSync(process.argv[2].replace(/panel-files\.js$/, "panel.js"), "utf8");
const definitions = panelSource.slice(panelSource.indexOf("const STRINGS"), panelSource.indexOf("export function createPanel"));
const shared = new Function("FILES_ERROR_KEYS", `${definitions}; return { STRINGS, ERROR_KEYS };`)(FILES_ERROR_KEYS);
for (const language of ["en", "vi"]) Object.assign(strings[language], shared.STRINGS[language]);
const translatorSource = panelSource.slice(panelSource.indexOf("  function errorMessage("), panelSource.indexOf("  async function request("));
ctx.errorMessage = new Function("t", "ERROR_KEYS", `${translatorSource}; return errorMessage;`)(t, shared.ERROR_KEYS);
const requestSource = panelSource.slice(panelSource.indexOf("  async function request("), panelSource.indexOf("  function isAdmin("));
for (const [language, expected] of [["en", "Invalid request or setting."], ["vi", "Yêu cầu hoặc thiết lập không hợp lệ."]]) {
  document.documentElement.lang = language;
  const response = { ok: false, status: 422, statusText: "Unprocessable Entity",
    json: async () => ({ detail: { code: "VALIDATION_ERROR", message: "Invalid request or setting." } }) };
  const request = new Function("t", "ERROR_KEYS", "errorMessage", "fetch", "ctx",
    `let epoch = 0, csrf = ""; ${requestSource}; return request;`)(t, shared.ERROR_KEYS, ctx.errorMessage,
    async () => response, { ApiError: class extends Error { constructor(status, message) { super(message); this.status = status; } } });
  await assert.rejects(request("POST", "/ext/users", { username: " " }), (error) =>
    error.status === 422 && error.code === "VALIDATION_ERROR" && error.message === expected);
}
document.documentElement.lang = "en";
const OriginalDateTimeFormat = Intl.DateTimeFormat;
let formatterConstructions = 0;
Intl.DateTimeFormat = class extends OriginalDateTimeFormat {
  constructor(...args) { super(...args); formatterConstructions++; }
};
const panel = createFilesPanel(ctx);
const openButton = findAll(viewerBar, (node) => node.classList.contains("files-open"))[0];
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

openButton.click();
await settle();
assert.equal(requests[0].method, "GET");
assert.equal(requests[0].path, "/ext/profiles/profile-a/files");
let fileName = findAll(modalRoot, (node) => node.classList.contains("files-filename"))[0];
assert.equal(fileName.textContent, "<img src=x onerror=alert(1)>.txt");
assert.equal(findAll(fileName, (node) => node.tagName === "IMG").length, 0);
let download = findAll(modalRoot, (node) => node.tagName === "A")[0];
assert.match(download.href, /%3Cimg%20src%3Dx%20onerror%3Dalert%281%29%3E\.txt/);
assert.match(download.href, /run_scope=scope%3Arun%2F1&entry_version=entry-1/);
const downloadFrame = findAll(document.body, (node) => node.tagName === "IFRAME")[0];
assert.equal(download.target, downloadFrame.name);
assert.equal(download.attributes.download, undefined);

const input = findAll(modalRoot, (node) => node.tagName === "INPUT" && node.type === "file")[0];
const file = { name: "raw.bin", size: 4, bytes: new Uint8Array([0, 255, 1, 2]) };
input.files = [file];
input.dispatch("change");
await settle();
const upload = requests.find((request) => request.method === "POST");
assert.equal(upload.path, "/ext/profiles/profile-a/files/raw.bin");
assert.equal(upload.body, file);
assert.equal(upload.options.binary, true);
assert.equal(upload.options.headers["X-Foxprofile-Run-Scope"], "scope:run/1");
const filesDrop = findAll(modalRoot, (node) => node.classList.contains("files-drop"))[0];
const dropFile = { name: "dropped.bin", size: 5, bytes: new Uint8Array([5, 4, 3, 2, 1]) };
let resolveDropUpload;
pendingUpload = { promise: new Promise((resolve) => { resolveDropUpload = resolve; }) };
const postsBeforeDrop = requests.filter((request) => request.method === "POST").length;
const dropped = filesDrop.dispatch("drop", { dataTransfer: { files: [dropFile] } });
assert.equal(dropped.defaultPrevented, true, "Files drop must prevent browser navigation");
assert.equal(dropped.propagationStopped, true, "Files drop must stop propagation to page handlers");
const dropUpload = requests.filter((request) => request.method === "POST").at(-1);
assert.equal(requests.filter((request) => request.method === "POST").length, postsBeforeDrop + 1);
assert.equal(dropUpload.path, "/ext/profiles/profile-a/files/dropped.bin");
assert.equal(dropUpload.body, dropFile, "Files drop uploads the dropped file");
assert.equal(dropUpload.options.headers["X-Foxprofile-Run-Scope"], "scope:run/1");
const busyDrop = filesDrop.dispatch("drop", { dataTransfer: { files: [file] } });
assert.equal(busyDrop.defaultPrevented, true, "Files drop remains handled while busy");
assert.equal(busyDrop.propagationStopped, true, "busy Files drop still stops page propagation");
assert.equal(requests.filter((request) => request.method === "POST").length, postsBeforeDrop + 1);
assert.equal(pageDropCount, 0, "Files drops never reach the page-level drop handler");
resolveDropUpload({ name: dropFile.name, size_bytes: dropFile.size, modified_at: "2026-11-29T12:00:00Z", entry_version: "entry-drop" });
pendingUpload = null;
await settle();
const staleDropArea = filesDrop;
fileName = findAll(modalRoot, (node) => node.classList.contains("files-filename") && node.textContent === "<img src=x onerror=alert(1)>.txt")[0];
const row = fileName.parentNode;
const deleteButton = findAll(row, (node) => node.tagName === "BUTTON" && node.textContent === "Delete")[0];
deleteButton.click();
await settle();
const removal = requests.find((request) => request.method === "DELETE");
assert.equal(confirmations.length, 1);
assert.equal(removal.options.headers["X-Foxprofile-Run-Scope"], "scope:run/1");
assert.equal(removal.options.headers["If-Match"], "entry-1");

downloadFrame.contentWindow = { location: { href: "about:blank" } };
downloadFrame.contentDocument = { body: { textContent: "" } };
downloadFrame.dispatch("load");
downloadFrame.contentWindow.location.href = download.href;
downloadFrame.contentDocument.body.textContent = "file bytes";
downloadFrame.dispatch("load");
assert.deepEqual(
  findAll(modalRoot, (node) => node.classList.contains("files-filename")).map((node) => node.textContent).sort(),
  ["dropped.bin", "raw.bin"],
);
downloadFrame.contentDocument.body.textContent = JSON.stringify({ detail: { code: "stale_run", message: "stale_run" } });
downloadFrame.dispatch("load");
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-filename")).length, 0);
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-status"))[0].textContent, "This profile run changed. Close Files and open it again to continue.");
assert.equal(requests.filter((request) => request.method === "GET").length, 1);
document.documentElement.lang = "vi";
panel.labels();
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-status"))[0].textContent, "Run của profile đã thay đổi. Đóng Files rồi mở lại để tiếp tục.");
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-foot"))[0].children.at(-1).textContent, "Đóng");
assert.equal(findAll(modalRoot, (node) => node.classList.contains("icon-btn"))[0].attributes["aria-label"], "Đóng");
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-drop-copy"))[0].textContent, "Thả một file vào đây để tải lên profile này");
assert.equal(downloadFrame.title, "Phản hồi tải xuống");

panel.close();
downloadFrame.contentDocument.body.textContent = JSON.stringify({ detail: { code: "stale_run", message: "stale_run" } });
downloadFrame.dispatch("load");
assert.equal(modalRoot.children.length, 0);
document.documentElement.lang = "en";
staleRefresh = true;
openButton.click();
await settle();
const refresh = findAll(modalRoot, (node) => node.tagName === "BUTTON" && node.textContent === "Refresh")[0];
refresh.click();
await settle();
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-filename")).length, 0);
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-status"))[0].textContent, "This profile run changed. Close Files and open it again to continue.");
assert.equal(requests.filter((request) => request.method === "GET").length, 3);
assert.equal(refresh.disabled, true);

panel.close();
assert.equal(document.body.classList.contains("files-open"), false);
requestErrorCode = "unknown_files_failure";
openButton.click();
await settle();
const unknownFileInput = findAll(modalRoot, (node) => node.tagName === "INPUT" && node.type === "file")[0];
unknownFileInput.files = [file];
unknownFileInput.dispatch("change");
await settle();
let errorStatus = findAll(modalRoot, (node) => node.classList.contains("files-status"))[0];
assert.equal(errorStatus.textContent, "Could not complete the Files action. Refresh and try again.");
assert.equal(errorStatus.textContent.includes("/private/worker/path"), false);
document.documentElement.lang = "vi";
panel.labels();
errorStatus = findAll(modalRoot, (node) => node.classList.contains("files-status"))[0];
assert.equal(errorStatus.textContent, "Không thể hoàn tất thao tác Files. Làm mới rồi thử lại.");
requestErrorCode = null;
panel.close();
document.documentElement.lang = "en";
profile.profile_id = "profile-b";
profile.name = "Fixture B";
openButton.click();
await settle();
const requestsBeforeLatePicker = requests.length;
unknownFileInput.files = [file];
unknownFileInput.dispatch("change");
const postsBeforeStaleDrop = requests.filter((request) => request.method === "POST").length;
const staleDrop = staleDropArea.dispatch("drop", { dataTransfer: { files: [dropFile] } });
assert.equal(staleDrop.defaultPrevented, true);
assert.equal(staleDrop.propagationStopped, true);
downloadFrame.dispatch("load");
await settle();
assert.equal(requests.length, requestsBeforeLatePicker, "A closed picker must not upload into the next profile");
assert.equal(requests.filter((request) => request.method === "POST").length, postsBeforeStaleDrop, "A stale Files drop must not upload into the next profile");
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-filename")).length, 1);
panel.close();
profile.profile_id = "profile-a";
profile.name = "Fixture A";
let resolvePending;
pendingList = { promise: new Promise((resolve) => { resolvePending = resolve; }) };
openButton.click();
const pending = requests.at(-1);
assert.equal(pending.method, "GET");
assert.equal(pending.options.signal.aborted, false);
panel.close();
assert.equal(pending.options.signal.aborted, true);
resolvePending({ run_scope: "scope:late", items: [], limits: {} });
await settle();
pendingList = null;
staleRefresh = false;

for (const delivery of ["request", "iframe"]) {
  for (const [code, en, vi] of [
    ["WORKER_UNAVAILABLE", "Execution worker is unavailable.", "Worker thực thi không khả dụng."],
    ["RUN_UNCERTAIN", "Browser stop is unverified. Contact an administrator.", "Chưa xác minh browser đã dừng. Liên hệ quản trị viên."],
    ["file_unavailable", "This file is no longer available.", "File này không còn khả dụng."],
    ["unknown_files_failure", "Could not complete the Files action. Refresh and try again.", "Không thể hoàn tất thao tác Files. Làm mới rồi thử lại."],
    ["STALE_RUN", "This profile run changed. Close Files and open it again to continue.", "Run của profile đã thay đổi. Đóng Files rồi mở lại để tiếp tục."],
  ]) {
    document.documentElement.lang = "en";
    openButton.click();
    await settle();
    if (delivery === "request") {
      requestErrorCode = code;
      const picker = findAll(modalRoot, (node) => node.tagName === "INPUT")[0];
      picker.files = [file]; picker.dispatch("change");
      await settle();
      requestErrorCode = null;
    } else {
      const frame = findAll(document.body, (node) => node.tagName === "IFRAME")[0];
      frame.contentWindow = { location: { href: findAll(modalRoot, (node) => node.tagName === "A")[0].href } };
      frame.contentDocument = { body: { textContent: JSON.stringify({ detail: { code } }) } };
      frame.dispatch("load");
    }
    const status = findAll(modalRoot, (node) => node.classList.contains("files-status"))[0];
    assert.equal(status.textContent, en, `${delivery}: ${code}`);
    document.documentElement.lang = "vi"; panel.labels();
    assert.equal(status.textContent, vi, `${delivery}: ${code} after locale change`);
    if (code === "STALE_RUN") {
      assert.equal(findAll(modalRoot, (node) => node.tagName === "A").length, 0);
      assert.equal(findAll(modalRoot, (node) => node.tagName === "BUTTON" && node.textContent === "Làm mới")[0].disabled, true);
    }
    panel.close();
  }
}

document.documentElement.lang = "en";
let rejectInitial;
pendingList = { promise: new Promise((_resolve, reject) => { rejectInitial = reject; }) };
openButton.click();
rejectInitial(new TypeError("Synthetic network interruption"));
await settle();
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-status"))[0].textContent,
  "Could not load Files. Close Files and open it again to retry.");
const initialRequests = requests.length;
const initialRefresh = findAll(modalRoot, (node) => node.tagName === "BUTTON" && node.textContent === "Refresh")[0];
assert.equal(initialRefresh.disabled, true);
initialRefresh.click();
assert.equal(requests.length, initialRequests, "An unbound view cannot retarget through scoped Refresh");
document.documentElement.lang = "vi"; panel.labels();
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-status"))[0].textContent,
  "Không thể tải Files. Đóng Files rồi mở lại để thử lại.");
panel.close(); pendingList = null;
openButton.click(); await settle();
assert.equal(findAll(modalRoot, (node) => node.tagName === "A").length, 1, "Explicit reopen acquires a fresh scope");
panel.close();

listedItems = Array.from({ length: 250 }, (_, index) => ({ name: `entry-${index}`, size_bytes: index,
  modified_at: "2026-11-28T12:00:00Z", entry_version: `version-${index}` }));
document.documentElement.lang = "en";
const beforePopulated = formatterConstructions;
openButton.click(); await settle();
assert.ok(formatterConstructions - beforePopulated <= 1, "One formatter serves the entire populated view");
const afterPopulated = formatterConstructions;
findAll(modalRoot, (node) => node.tagName === "BUTTON" && node.textContent === "Refresh")[0].click();
await settle();
assert.equal(formatterConstructions, afterPopulated, "Busy and refreshed renders reuse the formatter");
document.documentElement.lang = "vi"; panel.labels();
assert.equal(formatterConstructions, afterPopulated + 1, "Locale change replaces one formatter");
const expectedDate = new OriginalDateTimeFormat("vi", { dateStyle: "medium", timeStyle: "short" }).format(new Date(listedItems[0].modified_at));
assert.equal(findAll(modalRoot, (node) => node.classList.contains("files-date"))[0].textContent, expectedDate);
const limitBox = findAll(modalRoot, (node) => node.classList.contains("files-limits"))[0];
assert.deepEqual(findAll(limitBox, (node) => node.classList.contains("data")).map((node) => node.textContent),
  ["100 B", "256 B", "512 B", "1.0 KiB", "4", "1"]);
panel.close();
Intl.DateTimeFormat = OriginalDateTimeFormat;

console.log("Files panel behavior passed");
