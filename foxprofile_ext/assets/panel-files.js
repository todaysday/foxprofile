const STRINGS = {
  en: {
    files: "Files", files_title: "Files", files_subtitle: "{name} · active profile Downloads",
    files_download_frame: "Download response",
    files_refresh: "Refresh", files_upload: "Choose file", files_drop: "Drop one file here to upload it to this profile",
    files_name: "Name", files_size: "Size", files_modified: "Modified", files_download: "Download", files_delete: "Delete",
    files_empty: "No files yet.", files_loading: "Loading files…", files_uploading: "Uploading…", files_refreshing: "Refreshing…", files_working: "Working…",
    files_uploaded: "Uploaded {name}.", files_deleted: "Deleted {name}.", files_delete_confirm: "Delete {name} from this profile?",
    files_limits: "Limits", files_per_upload: "Upload per file", files_folder_limit: "Files folder", files_download_limit: "Download per file",
    files_staging_limit: "Master staging", files_transfer_limit: "Transfers", files_uploads_limit: "Uploads per profile",
    files_stale_run: "This profile run changed. Close Files and open it again to continue.",
    files_single_file: "Upload one file at a time.", files_no_run: "Start this profile to open Files.",
    files_error: "Could not complete the Files action. Refresh and try again.",
    files_open_error: "Could not load Files.", files_reopen: "Close Files and open it again to retry.",
    files_err_profile_not_running: "Start this profile to view its files.", files_err_profile_busy: "This profile is busy. Try again later.",
    files_err_file_exists: "A file with this name already exists.", files_err_file_partial: "This browser download is still in progress.",
    files_err_stale_entry: "This file changed. Refresh the list before trying again.", files_err_file_changed: "This file changed before it could be downloaded.",
    files_err_folder_too_large: "This Files folder has too many entries to list.", files_err_upload_too_large: "This file exceeds the upload limit.",
    files_err_folder_quota: "This Files folder would exceed its size limit.", files_err_download_too_large: "This file exceeds the download limit.",
    files_err_staging_budget: "Shared transfer storage is busy. Try again later.", files_err_transfer_limit: "The transfer limit is busy. Try again later.",
    files_err_insufficient_storage: "There is not enough storage space to complete this action.",
    files_err_transfer_timeout: "The transfer took too long. Try again.",
    files_err_file_unavailable: "This file is no longer available.", files_err_invalid_filename: "This file name is not supported.",
    files_err_invalid_source: "This file source is not supported.",
    files_err_run_scope_required: "Close and reopen Files to get the current run.", files_err_entry_version_required: "Refresh the file list before trying again.",
    files_err_length_mismatch: "The uploaded file was incomplete. Try again.", files_err_binary_body_required: "The file upload could not be read. Try again.",
  },
  vi: {
    files: "Files", files_title: "Files", files_subtitle: "{name} · Downloads của profile đang chạy",
    files_download_frame: "Phản hồi tải xuống",
    files_refresh: "Làm mới", files_upload: "Chọn file", files_drop: "Thả một file vào đây để tải lên profile này",
    files_name: "Tên", files_size: "Kích thước", files_modified: "Đã sửa đổi", files_download: "Tải xuống", files_delete: "Xoá",
    files_empty: "Chưa có file nào.", files_loading: "Đang tải danh sách file…", files_uploading: "Đang tải lên…", files_refreshing: "Đang làm mới…", files_working: "Đang xử lý…",
    files_uploaded: "Đã tải lên {name}.", files_deleted: "Đã xoá {name}.", files_delete_confirm: "Xoá {name} khỏi profile này?",
    files_limits: "Giới hạn", files_per_upload: "Mỗi lượt tải lên", files_folder_limit: "Thư mục Files", files_download_limit: "Mỗi lượt tải xuống",
    files_staging_limit: "Staging trên Master", files_transfer_limit: "Lượt truyền", files_uploads_limit: "Lượt tải lên/profile",
    files_stale_run: "Run của profile đã thay đổi. Đóng Files rồi mở lại để tiếp tục.",
    files_single_file: "Mỗi lần chỉ tải lên một file.", files_no_run: "Hãy mở profile này để dùng Files.",
    files_error: "Không thể hoàn tất thao tác Files. Làm mới rồi thử lại.",
    files_open_error: "Không thể tải Files.", files_reopen: "Đóng Files rồi mở lại để thử lại.",
    files_err_profile_not_running: "Hãy mở profile để xem file.", files_err_profile_busy: "Profile đang bận. Hãy thử lại sau.",
    files_err_file_exists: "Đã có file cùng tên.", files_err_file_partial: "Browser vẫn đang tải file này.",
    files_err_stale_entry: "File đã thay đổi. Làm mới danh sách rồi thử lại.", files_err_file_changed: "File đã thay đổi trước khi tải xuống.",
    files_err_folder_too_large: "Thư mục Files có quá nhiều mục để liệt kê.", files_err_upload_too_large: "File vượt quá giới hạn tải lên.",
    files_err_folder_quota: "Thư mục Files sẽ vượt quá giới hạn dung lượng.", files_err_download_too_large: "File vượt quá giới hạn tải xuống.",
    files_err_staging_budget: "Dung lượng truyền dùng chung đang bận. Hãy thử lại sau.", files_err_transfer_limit: "Đã bận hết lượt truyền. Hãy thử lại sau.",
    files_err_insufficient_storage: "Không đủ dung lượng để hoàn tất thao tác này.",
    files_err_transfer_timeout: "Truyền file quá lâu. Hãy thử lại.",
    files_err_file_unavailable: "File này không còn khả dụng.", files_err_invalid_filename: "Tên file này không được hỗ trợ.",
    files_err_invalid_source: "Nguồn file này không được hỗ trợ.",
    files_err_run_scope_required: "Đóng Files rồi mở lại để lấy run hiện tại.", files_err_entry_version_required: "Làm mới danh sách file rồi thử lại.",
    files_err_length_mismatch: "File tải lên chưa đầy đủ. Hãy thử lại.", files_err_binary_body_required: "Không thể đọc file tải lên. Hãy thử lại.",
  },
};
export const FILES_ERROR_KEYS = {
  profile_not_running: "files_err_profile_not_running", profile_busy: "files_err_profile_busy", stale_entry: "files_err_stale_entry",
  file_exists: "files_err_file_exists", file_partial: "files_err_file_partial", file_changed: "files_err_file_changed",
  file_unavailable: "files_err_file_unavailable", files_unavailable: "files_err_file_unavailable",
  invalid_name: "files_err_invalid_filename", invalid_source: "files_err_invalid_source",
  run_scope_required: "files_err_run_scope_required",
  entry_version_required: "files_err_entry_version_required", length_mismatch: "files_err_length_mismatch", binary_body_required: "files_err_binary_body_required",
  folder_too_large: "files_err_folder_too_large", upload_too_large: "files_err_upload_too_large", folder_quota: "files_err_folder_quota",
  download_too_large: "files_err_download_too_large", staging_budget: "files_err_staging_budget", transfer_limit: "files_err_transfer_limit",
  insufficient_storage: "files_err_insufficient_storage", transfer_timeout: "files_err_transfer_timeout",
};

export function createFilesPanel(ctx) {
  for (const language of ["en", "vi"]) Object.assign(ctx.strings[language], STRINGS[language]);
  const { $, h, t, modal, modalHead, confirmDialog, toast } = ctx;
  const openButton = h("button", { class: "btn btn-line files-open", type: "button", onclick: open });
  $("v-newtab").after(openButton);

  let closeModal = null;
  let generation = 0;
  let controllers = new Set();
  let view = null;
  let dateFormatter = null, dateLocale = null;

  function labels() {
    openButton.textContent = t("files");
    openButton.title = t("files_no_run");
    if (view?.ui) {
      view.ui.title.textContent = t("files_title");
      view.ui.subtitle.textContent = t("files_subtitle", { name: view.profile.name });
      view.ui.headerClose.title = t("close");
      view.ui.headerClose.setAttribute("aria-label", t("close"));
      view.ui.footerClose.textContent = t("close");
      view.ui.dropCopy.textContent = t("files_drop");
      view.downloadFrame.title = t("files_download_frame");
    }
    if (view) render();
  }

  function reset() {
    if (view) close();
    openButton.textContent = t("files");
  }

  function currentProfile() {
    const profile = ctx.profile();
    return profile?.state === "running" ? profile : null;
  }

  function open() {
    if (view) return;
    const profile = currentProfile();
    if (!profile) { toast(t("files_no_run"), true); return; }
    const version = ++generation;
    const scopedRequest = ctx.scopedRequest();
    view = { profile, scopedRequest, scope: null, items: [], limits: null, busy: false, stale: false, messageKey: "files_loading", messageVars: {}, error: false };
    document.body.classList.add("files-open");
    closeModal = modal((closeDialog) => {
      closeModal = closeDialog;
      return buildDialog(version, () => close());
    }, { wide: true, onDismiss: () => close() });
    const overlay = $("modal-root").lastElementChild;
    overlay?.classList.add("files-modal-bg");
    void list(version, false);
  }

  function close() {
    if (!view && !closeModal) return;
    ++generation;
    for (const controller of controllers) controller.abort();
    controllers = new Set();
    const downloadFrame = view?.downloadFrame;
    view = null;
    document.body.classList.remove("files-open");
    downloadFrame?.remove();
    const closeDialog = closeModal;
    closeModal = null;
    closeDialog?.();
  }

  function valid(version, profileId) {
    return version === generation && view?.profile.profile_id === profileId && currentProfile()?.profile_id === profileId;
  }

  function pathFor(profile) {
    return `/ext/profiles/${encodeURIComponent(profile.profile_id)}/files`;
  }

  function fileSegment(name) {
    return encodeURIComponent(name).replace(/[!'()*]/g, (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`);
  }

  function query(values) {
    return new URLSearchParams(values).toString();
  }

  function controller() {
    const value = new AbortController();
    controllers.add(value);
    return value;
  }

  function finishController(value) {
    controllers.delete(value);
  }

  function stale(version, profileId) {
    if (!valid(version, profileId)) return;
    view.stale = true;
    view.scope = null;
    view.items = [];
    view.limits = null;
    view.messageKey = "files_stale_run";
    view.messageVars = {};
    view.error = true;
    for (const active of controllers) active.abort();
    render();
  }

  function showError(error, version, profileId) {
    if (!valid(version, profileId)) return;
    if (error.code === "stale_run" || error.code === "STALE_RUN") {
      stale(version, profileId);
      return;
    }
    view.messageKey = view.scope ? "files_error" : "files_open_error";
    view.messageVars = { code: typeof error.code === "string" ? error.code : null };
    view.error = true;
    render();
  }

  function inspectDownloadResponse(frame, version, profileId) {
    if (!valid(version, profileId)) return;
    try {
      const href = frame.contentWindow?.location?.href;
      if (!href || href === "about:blank") return;
      const text = frame.contentDocument?.body?.textContent?.trim();
      if (!text) return;
      const data = JSON.parse(text);
      const code = data?.detail?.code;
      if (typeof code === "string") showError({ code }, version, profileId);
    } catch {}
  }

  async function list(version, manual) {
    const snapshot = view;
    if (!snapshot || !valid(version, snapshot.profile.profile_id) || snapshot.busy || snapshot.stale) return;
    const profileId = snapshot.profile.profile_id;
    const requestController = controller();
    snapshot.busy = true;
    snapshot.messageKey = manual ? "files_refreshing" : "files_loading";
    snapshot.messageVars = {};
    snapshot.error = false;
    render();
    const suffix = manual && snapshot.scope ? `?${query({ run_scope: snapshot.scope })}` : "";
    try {
      const data = await snapshot.scopedRequest("GET", pathFor(snapshot.profile) + suffix, undefined, { signal: requestController.signal });
      if (!valid(version, profileId)) return;
      snapshot.scope = data.run_scope;
      snapshot.items = Array.isArray(data.items) ? data.items : [];
      snapshot.limits = data.limits || null;
      snapshot.messageKey = snapshot.items.length ? "" : "files_empty";
      snapshot.messageVars = {};
      snapshot.error = false;
    } catch (error) {
      if (error.name === "AbortError" || !valid(version, profileId)) return;
      showError(error, version, profileId);
    } finally {
      finishController(requestController);
      if (valid(version, profileId)) {
        snapshot.busy = false;
        render();
      }
    }
  }

  function formatBytes(bytes) {
    const size = Number(bytes);
    if (!Number.isFinite(size) || size < 0) return "—";
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let value = size, unit = 0;
    while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
    const digits = unit === 0 || value >= 100 ? 0 : 1;
    return `${value.toFixed(digits)} ${units[unit]}`;
  }

  function formatDate(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    const language = document.documentElement.lang || "en";
    if (dateLocale !== language) {
      dateFormatter = new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" });
      dateLocale = language;
    }
    return dateFormatter.format(date);
  }

  function buildDialog(version, close) {
    const body = h("div", { class: "modal-body files-body" });
    const refreshButton = h("button", { class: "btn btn-line", type: "button", onclick: () => void list(version, true) });
    const fileInput = h("input", { type: "file", class: "hidden", onchange: () => {
      const selectedFile = fileInput.files?.[0];
      fileInput.value = "";
      if (selectedFile) void upload([selectedFile], version);
    } });
    const uploadButton = h("button", { class: "btn btn-act", type: "button", onclick: () => fileInput.click() });
    const dropCopy = h("span", { class: "files-drop-copy" }, t("files_drop"));
    const drop = h("div", { class: "files-drop", ondragover: (event) => { event.preventDefault(); event.stopPropagation(); drop.classList.add("dragging"); },
      ondragleave: (event) => { event.preventDefault(); event.stopPropagation(); drop.classList.remove("dragging"); },
      ondrop: (event) => { event.preventDefault(); event.stopPropagation(); drop.classList.remove("dragging"); void upload([...event.dataTransfer.files], version); } },
      dropCopy, uploadButton, fileInput);
    const status = h("div", { class: "msg files-status", role: "status", "aria-live": "polite" });
    const limits = h("div", { class: "files-limits" });
    const table = h("div", { class: "files-table" });
    const profileId = view.profile.profile_id;
    const downloadFrame = h("iframe", { class: "hidden files-download-frame", name: `files-download-${version}`,
      title: t("files_download_frame"), onload: () => inspectDownloadResponse(downloadFrame, version, profileId) });
    const header = modalHead(t("files_title"), t("files_subtitle", { name: view.profile.name }), close);
    const headerCopy = header.children[0];
    const headerClose = header.children[1];
    const footerClose = h("button", { class: "btn btn-line", type: "button", onclick: close }, t("close"));
    const box = h("div", { class: "files-dialog" },
      header,
      body,
      h("div", { class: "modal-foot files-foot" }, refreshButton, h("span", { class: "files-foot-spacer" }), footerClose));
    body.append(drop, limits, status, table);
    view.downloadFrame = downloadFrame;
    document.body.append(downloadFrame);
    view.ui = { title: headerCopy.children[0], subtitle: headerCopy.children[1], headerClose, footerClose,
      body, refreshButton, uploadButton, fileInput, drop, dropCopy, status, limits, table };
    render();
    return box;
  }

  async function upload(files, version) {
    const snapshot = view;
    if (!snapshot || !valid(version, snapshot.profile.profile_id) || snapshot.busy || snapshot.stale) return;
    if (files.length !== 1) { snapshot.messageKey = "files_single_file"; snapshot.messageVars = {}; snapshot.error = true; render(); return; }
    const file = files[0];
    if (!snapshot.scope) return;
    const profileId = snapshot.profile.profile_id;
    const requestController = controller();
    snapshot.busy = true;
    snapshot.messageKey = "files_uploading";
    snapshot.messageVars = {};
    snapshot.error = false;
    render();
    try {
      const result = await snapshot.scopedRequest("POST", `${pathFor(snapshot.profile)}/${fileSegment(file.name)}`, file,
        { binary: true, headers: { "X-Foxprofile-Run-Scope": snapshot.scope }, signal: requestController.signal });
      if (!valid(version, profileId)) return;
      if (result && result.name) {
        const index = snapshot.items.findIndex((item) => item.name === result.name);
        if (index === -1) snapshot.items.push(result); else snapshot.items[index] = result;
      }
      snapshot.messageKey = "files_uploaded";
      snapshot.messageVars = { name: file.name };
      snapshot.error = false;
    } catch (error) {
      if (error.name === "AbortError" || !valid(version, profileId)) return;
      showError(error, version, profileId);
    } finally {
      finishController(requestController);
      if (valid(version, profileId)) { snapshot.busy = false; render(); }
    }
  }

  async function remove(item, version) {
    const snapshot = view;
    if (!snapshot || !valid(version, snapshot.profile.profile_id) || snapshot.busy || snapshot.stale || !snapshot.scope) return;
    if (!(await confirmDialog(t("files_delete_confirm", { name: item.name }), t("files_delete"), true))) return;
    if (!valid(version, snapshot.profile.profile_id) || snapshot.stale || snapshot.busy || !snapshot.scope || !view.ui?.table.isConnected) return;
    const profileId = snapshot.profile.profile_id;
    const requestController = controller();
    snapshot.busy = true;
    snapshot.messageKey = "files_working";
    snapshot.messageVars = {};
    snapshot.error = false;
    render();
    try {
      await snapshot.scopedRequest("DELETE", `${pathFor(snapshot.profile)}/${fileSegment(item.name)}`, undefined,
        { headers: { "X-Foxprofile-Run-Scope": snapshot.scope, "If-Match": item.entry_version }, signal: requestController.signal });
      if (!valid(version, profileId)) return;
      snapshot.items = snapshot.items.filter((entry) => entry.name !== item.name);
      snapshot.messageKey = "files_deleted";
      snapshot.messageVars = { name: item.name };
      snapshot.error = false;
    } catch (error) {
      if (error.name === "AbortError" || !valid(version, profileId)) return;
      showError(error, version, profileId);
    } finally {
      finishController(requestController);
      if (valid(version, profileId)) { snapshot.busy = false; render(); }
    }
  }

  function renderLimits(target) {
    target.replaceChildren();
    if (!view?.limits) return;
    const limits = view.limits;
    function value(label, amount, bytes = true) {
      const formatted = bytes ? formatBytes(amount) : Number(amount).toLocaleString();
      return h("span", {}, h("b", {}, t(label)), " ", h("span", { class: "data" }, formatted));
    }
    target.append(h("b", {}, `${t("files_limits")}:`),
      value("files_per_upload", limits.max_upload_bytes),
      value("files_folder_limit", limits.max_profile_upload_bytes),
      value("files_download_limit", limits.max_download_bytes),
      value("files_staging_limit", limits.max_master_staging_bytes),
      value("files_transfer_limit", limits.max_transfers, false),
      value("files_uploads_limit", limits.max_uploads_per_profile, false));
  }

  function render() {
    if (!view?.ui) return;
    const state = view, version = generation, { refreshButton, uploadButton, drop, status, limits, table } = state.ui;
    refreshButton.textContent = t("files_refresh");
    refreshButton.disabled = state.busy || state.stale || !state.scope;
    uploadButton.textContent = t("files_upload");
    uploadButton.disabled = state.busy || state.stale || !state.scope;
    drop.classList.toggle("disabled", state.busy || state.stale || !state.scope);
    let message = "";
    if (state.messageVars.code) message = ctx.errorMessage(state.messageVars.code, undefined, state.messageKey);
    else if (state.messageKey) message = t(state.messageKey, state.messageVars);
    if (state.messageKey === "files_open_error") message += ` ${t("files_reopen")}`;
    status.textContent = message;
    status.className = `msg files-status${state.error ? " err" : message ? " info" : ""}`;
    renderLimits(limits);
    table.replaceChildren();
    if (!state.items.length) return;
    table.append(h("div", { class: "files-row files-head" },
      h("span", {}, t("files_name")), h("span", {}, t("files_size")), h("span", {}, t("files_modified")), h("span", { class: "files-actions" })));
    for (const item of state.items) {
      const params = { run_scope: state.scope, entry_version: item.entry_version };
      const href = `/api/v1${pathFor(state.profile)}/${fileSegment(item.name)}?${query(params)}`;
      const download = h("a", { class: "btn btn-line", href, target: `files-download-${version}` }, t("files_download"));
      const removeButton = h("button", { class: "btn btn-line", type: "button", disabled: state.busy || state.stale,
        onclick: () => void remove(item, version) }, t("files_delete"));
      table.append(h("div", { class: "files-row" },
        h("span", { class: "files-filename", title: item.name }, item.name),
        h("span", { class: "data files-size" }, formatBytes(item.size_bytes)),
        h("span", { class: "files-date" }, formatDate(item.modified_at)),
        h("span", { class: "files-actions" }, download, removeButton)));
    }
  }

  labels();
  return { labels, reset, close };
}
