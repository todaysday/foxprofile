function viewerScrollOption(profile) {
  const vi = document.documentElement.lang === "vi";
  const label = vi ? "Đảo chiều cuộn" : "Reverse scroll";
  const hint = vi ? "Đảo chiều cuộn dọc của chuột và bàn di chuột trong Viewer." :
    "Invert vertical wheel and trackpad scrolling in Viewer.";
  return h("label", { class: "ublock-option" },
    h("div", {}, h("strong", {}, label), h("div", { class: "hint" }, hint)),
    h("input", { id: "f-reverse-scroll", class: "ublock-switch", type: "checkbox", role: "switch",
      "aria-label": label, checked: profile?.reverse_scroll === true }));
}

// --- Remote viewer -----------------------------------------------------------
let viewing = null, viewTimer = null, shotUrl = null, shotInFlight = null;
function page(path) { return `/browser/${enc(viewing)}/page/${path}`; }
async function openViewer(p) {
  panel?.files?.close();
  ++privateGeneration;
  if (viewing) {
    const previous = viewerLifetime;
    await closeViewer();
    if (viewerLifetime !== previous + 1) return;
  }
  ++viewerLifetime; advanceViewerGeneration();
  viewing = profileLocator(p);
  $("v-name").textContent = p.name;
  $("viewer").classList.remove("hidden");
  await resumeViewer();
}
async function closeViewer() {
  $("viewer-options")?.remove();
  panel?.files?.close();
  const viewer = ++viewerLifetime;
  advanceViewerGeneration();
  if (manualActive) await panel?.manual?.close(false);
  if (viewer !== viewerLifetime) return;
  clearInterval(viewTimer); viewTimer = null; viewing = null;
  if (shotUrl) { URL.revokeObjectURL(shotUrl); shotUrl = null; }
  const img = $("v-screen"); if (img) img.src = "";
  $("viewer").classList.add("hidden");
  refresh();
}
async function resumeViewer() {
  const viewer = viewerLifetime;
  await updateScreen(true);
  if (viewer === viewerLifetime && viewing && !manualActive && !viewTimer) viewTimer = setInterval(() => updateScreen(false), 2000);
}
let frameSequence = 0, frameActionInFlight = null, refreshPending = false;
let pngUntil = 0, selectingTab = null, tabImage = null;
async function displayFrame(response, viewer, sequence) {
  const frame = await response.blob();
  if (viewer !== viewerGeneration || sequence !== frameSequence || manualActive || !viewing) return;
  syncPageScroll(response.headers.get("X-Viewer-Scroll"));
  const [x, y] = (response.headers.get("X-Viewer-Cursor") || "").split(",").map(Number);
  if (response.headers.has("X-Viewer-Cursor")) showPointer({ x, y });
  const url = URL.createObjectURL(frame);
  if (screen.inert) tabImage = url;
  $("v-screen").src = url;
  if (shotUrl) URL.revokeObjectURL(shotUrl);
  shotUrl = url;
}
async function updateScreen(withTabs) {
  if (!viewing || manualActive || selectingTab === viewerGeneration || frameActionInFlight === viewerGeneration || document.hidden) return;
  if (shotInFlight === viewerGeneration) {
    if (withTabs) refreshPending = true;
    return;
  }
  const viewer = viewerGeneration, sequence = ++frameSequence;
  shotInFlight = viewer;
  refreshPending = false;
  try {
    const path = page("screenshot");
    let res;
    if (performance.now() >= pngUntil) {
      try {
        res = await api("GET", path, undefined, { raw: true, frame: true });
      } catch (error) {
        if (error.status !== 500 || viewer !== viewerGeneration || sequence !== frameSequence) throw error;
        // Retry only the read, then give slow pages a minute before probing WebP again.
        pngUntil = performance.now() + 60000;
      }
    }
    const fallback = !res;
    if (fallback) res = await api("GET", path, undefined, { raw: true });
    await displayFrame(res, viewer, sequence);
    if (viewer !== viewerGeneration || sequence !== frameSequence) return;
    if (fallback) {
      const metrics = await api("POST", page("evaluate"), { script: `() => {
        const root = document.scrollingElement;
        return root && [root.scrollTop, root.clientHeight, root.scrollHeight];
      }` }).catch(() => null);
      if (viewer === viewerGeneration && sequence === frameSequence && Array.isArray(metrics?.result)) {
        syncPageScroll(metrics.result.join(","));
      }
    }
    if (withTabs && viewer === viewerGeneration && sequence === frameSequence) await updateTabs();
  } catch (e) {
    // 503: still starting, the next tick retries. 409: the browser is gone.
    if (viewer === viewerGeneration && [403, 404, 409].includes(e.status)) {
      toast(e.status === 409 ? t("stopped", { name: $("v-name").textContent }) : e.message, true);
      closeViewer();
    }
  } finally {
    if (shotInFlight === viewer) {
      shotInFlight = null;
      if (refreshPending && viewer === viewerGeneration) void updateScreen(true);
    }
  }
}
async function updateTabs() {
  if (!viewing || manualActive) return;
  const viewer = viewerGeneration;
  const { tabs } = await api("GET", page("tabs"));
  if (viewer !== viewerGeneration || manualActive || !viewing) return;
  renderTabs(tabs, viewer);
}
function renderTabs(tabs, viewer) {
  const active = tabs.find((x) => x.active);
  if (active && document.activeElement !== $("v-url")) $("v-url").value = active.url;
  $("v-tabs").replaceChildren(...tabs.map(tab => {
    const title = tab.title || tab.url;
    const select = h("button", { class: tab.active ? "active" : "", title: tab.url,
      onclick: () => {
        if (viewer !== viewerGeneration) return;
        if (!tab.active) selectViewerTab(tabs, tab.index);
      } }, title);
    if (tabs.length < 2) return select;
    const label = t("close_tab", { name: title });
    const close = h("button", { type: "button", class: "tab-close", title: label,
      "aria-label": label, onclick: () => closeViewerTab(tabs, tab.index, viewer) }, "×");
    return h("div", { class: "viewer-tab" }, select, close);
  }));
}

function selectViewerTab(tabs, index) {
  const viewer = advanceViewerGeneration({ keepPointer: true });
  selectingTab = viewer;
  screen.inert = true;
  scrollStatus.textContent = document.documentElement.lang === "vi" ? "Đang chuyển tab…" : "Switching tab…";
  scrollStatus.classList.remove("hidden");
  // Keep every tab clickable while the previous action finishes.
  renderTabs(tabs.map(tab => ({ ...tab, active: tab.index === index })), viewer);
  const path = page(`tabs/${index}/select`);
  actionQueue = actionQueue.then(async () => {
    if (viewer !== viewerGeneration) return;
    try {
      const result = await api("POST", path);
      if (viewer !== viewerGeneration) return;
      renderTabs(result.tabs, viewer);
    } catch (error) {
      if (viewer !== viewerGeneration) return;
      if (error.status !== 401) toast(error.message, true);
      void updateTabs().catch(() => {});
    } finally {
      if (viewer === viewerGeneration) {
        selectingTab = null;
        void updateScreen(false);
      }
    }
  });
}

function closeViewerTab(tabs, index, viewer) {
  if (!viewing || manualActive || viewer !== viewerGeneration) return;
  flushWheel();
  const strip = $("v-tabs");
  if (strip.inert) return;
  strip.inert = true;
  actionQueue = actionQueue.then(async () => {
    if (viewer !== viewerGeneration) return;
    const generation = advanceViewerGeneration({ keepPointer: true });
    try {
      // Tab indices shift when a page closes itself. Check before deleting.
      const { tabs: live } = await api("GET", page("tabs"));
      if (generation !== viewerGeneration) return;
      if (live.length !== tabs.length || live.some((tab, i) =>
          tab.index !== tabs[i].index || tab.url !== tabs[i].url || tab.title !== tabs[i].title)) {
        toast(t("tabs_changed"), true);
        return;
      }
      const active = live.findIndex(tab => tab.active);
      const result = await api("DELETE", page(`tabs/${index}`));
      if (generation !== viewerGeneration || active < 0 || active === index) return;
      // The controller selects the last page after a close. Preserve a background close.
      const next = active > index ? active - 1 : active;
      const target = result.tabs[next];
      if (target && !target.active && target.url === live[active].url) {
        await api("POST", page(`tabs/${next}/select`));
      }
    } catch (error) {
      if (generation === viewerGeneration && error.status !== 401) toast(error.message, true);
    } finally {
      if (generation === viewerGeneration) await updateScreen(true);
    }
  }).finally(() => { strip.inert = false; });
}

let actionQueue = Promise.resolve(), pendingText = null;
function act(method, path, body, feedback = null) {
  flushClick();
  flushWheel();
  const viewer = viewerGeneration, actor = actorGeneration;
  if (path.endsWith("/keyboard") && pendingText?.viewer === viewer && pendingText.actor === actor && pendingText.body.text.length + body.text.length <= 20000) {
    pendingText.body.text += body.text;
    return actionQueue;
  }
  pendingText = path.endsWith("/keyboard") ? { viewer, actor, body } : null;
  const text = pendingText;
  const operation = actionQueue.then(async () => {
    if (pendingText === text) pendingText = null;
    if (!viewing || manualActive || viewer !== viewerGeneration || actor !== actorGeneration) { feedback?.remove(); return; }
    const frameAction = path.endsWith("/click-at") || path.endsWith("/viewer-scroll") ||
      (path.endsWith("/viewer-pointer") && body.kind !== "wheel");
    if (frameAction) { frameActionInFlight = viewer; refreshPending = false; }
    const sequence = ++frameSequence;
    try {
      stopTracking = panel?.trackCursor?.(showPointer);
      const response = await api(method, path, body, { raw: frameAction, frame: frameAction });
      finishClickFeedback(feedback, true, viewer, actor);
      if (frameAction && response.headers.get("content-type")?.startsWith("image/")) {
        if (pendingScroll === operation) pendingScroll = null;
        await displayFrame(response, viewer, sequence);
        if (viewer === viewerGeneration) void updateTabs().catch(() => {});
        return;
      }
      const result = frameAction ? await response.json() : response;
      if (viewer === viewerGeneration && result?.native_popup && body?.kind === "right") {
        // Browser chrome is outside page.screenshot. Use the protected in-panel display.
        await panel.manual.start();
        return;
      }
      if (viewer === viewerGeneration && body?.viewer && result?.menu) {
        showViewerOptions(result.menu, body);
        return;
      }
    } catch (e) { finishClickFeedback(feedback, false, viewer, actor); if (e.status !== 401) toast(e.message, true); }
    finally {
      stopTracking?.();
      stopTracking = null;
      if (frameAction && frameActionInFlight === viewer) frameActionInFlight = null;
    }
    if (viewer === viewerGeneration) void updateScreen(true);
  });
  actionQueue = operation;
  return operation;
}

$("v-close").onclick = closeViewer;
$("v-back").onclick = () => act("POST", page("back"));
$("v-reload").onclick = () => act("POST", page("press"), { key: "F5" });
$("v-newtab").onclick = () => { advanceViewerGeneration({ keepPointer: true }); act("POST", page("tabs"), { url: null }); };
$("v-nav").onsubmit = (e) => { e.preventDefault(); act("POST", page("navigate"), { url: $("v-url").value.trim() }); };
function showViewerOptions(menu, point) {
  $("viewer-options")?.remove();
  const img = $("v-screen"), rect = img.getBoundingClientRect();
  const viewer = viewerGeneration;
  const dialog = h("dialog", { id: "viewer-options", "aria-label": "Options" });
  menu.options.forEach((option, index) => {
    const selected = index === menu.selected;
    dialog.append(h("button", {
      type: "button", disabled: option.disabled, autofocus: selected,
      onclick: () => {
        dialog.close();
        if (viewer === viewerGeneration && !selected) {
          act("POST", page("click-at"), { ...point, menu_id: menu.id, option_index: index });
        }
      },
    }, (selected ? "✓ " : "") + option.label));
  });
  dialog.onclick = (e) => { if (e.target === dialog) dialog.close(); };
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
  const x = rect.left + point.x * rect.width / img.naturalWidth;
  const y = rect.top + point.y * rect.height / img.naturalHeight;
  dialog.style.left = Math.max(0, Math.min(x, innerWidth - dialog.offsetWidth)) + "px";
  dialog.style.top = Math.max(0, Math.min(y, innerHeight - dialog.offsetHeight)) + "px";
}
const screen = $("v-screen");
// The local scrollbar mirrors the remote document, independently of image scaling.
const viewport = h("div", { class: "viewer-viewport" });
const spacer = h("div", { "aria-hidden": "true" });
const rail = h("div", { id: "v-page-scroll", class: "hidden", tabindex: "0",
  role: "region", "aria-controls": "v-screen" }, spacer);
const imageWrap = screen.parentElement;
imageWrap.before(viewport);
viewport.append(imageWrap, rail);
// One pointer for both frame metadata and live samples. Keep coordinates in page CSS pixels.
const pointer = h("span", { class: "viewer-cursor", "aria-hidden": "true" });
let pointerPoint = null, stopTracking = null;
function showPointer(point) {
  pointerPoint = point;
  drawPointer();
}
function drawPointer() {
  const { x, y } = pointerPoint || {};
  if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 ||
      x >= screen.naturalWidth || y >= screen.naturalHeight) {
    pointer.remove();
    return;
  }
  placeOnScreen(pointer, pointerPoint);
}
const scrollStatus = h("span", { class: "viewer-scroll-status hidden", role: "status" });
viewport.append(scrollStatus);
screen.addEventListener("load", () => {
  if (screen.inert && screen.currentSrc !== tabImage) return;
  screen.inert = false;
  tabImage = null;
  drawPointer();
  if (!pendingScroll) scrollStatus.classList.add("hidden");
});
new ResizeObserver(drawPointer).observe(screen);

let syncedTop = 0, scrolling = false, remoteRange = 0, pendingScroll = null;

function syncPageScroll(header) {
  if (scrolling || pendingScroll || !header) return;
  const [top, height, total] = (header || "").split(",").map(Number);
  if (!(height > 0 && total > height && top >= 0)) {
    rail.classList.add("hidden");
    return;
  }
  rail.setAttribute("aria-label", document.documentElement.lang === "vi" ? "Cuộn trang" : "Scroll page");
  rail.classList.remove("hidden");
  spacer.style.height = Math.min(1000000, 100 * total / height) + "%";
  remoteRange = total - height;
  rail.scrollTop = top / remoteRange * (rail.scrollHeight - rail.clientHeight);
  syncedTop = rail.scrollTop;
}

rail.addEventListener("scroll", () => {
  if (!rail.classList.contains("hidden")) scrolling = rail.scrollTop !== syncedTop;
});
rail.addEventListener("scrollend", () => {
  const max = rail.scrollHeight - rail.clientHeight;
  if (!scrolling || max <= 0 || manualActive || !viewing) return;
  scrolling = false;
  syncedTop = rail.scrollTop;
  // Keep the destination from the displayed frame even if more articles load in transit.
  const target = Math.round(remoteRange * Math.min(1, Math.max(0, syncedTop / max)));
  scrollStatus.textContent = document.documentElement.lang === "vi" ? "Đang cập nhật…" : "Updating…";
  scrollStatus.classList.remove("hidden");
  const profile = profiles.find(p => profileLocator(p) === viewing);
  const framed = panel?.personal && profile?.engine === "camoufox";
  const request = framed
    ? act("POST", `/ext/profiles/${enc(profile.profile_id)}/viewer-scroll`, { top: target })
    : act("POST", page("evaluate"), { script: `() => {
        document.scrollingElement?.scrollTo({top: ${target}, behavior: "instant"});
      }` });
  pendingScroll = request;
  request.finally(() => {
    if (pendingScroll !== request) return;
    pendingScroll = null;
  });
});

function advanceViewerGeneration({ keepPointer = false } = {}) {
  clearTimeout(pendingClick?.timer);
  pendingClick = null;
  pointerStart = null;
  stopTracking?.();
  stopTracking = null;
  if (!keepPointer) showPointer(null);
  rail.classList.add("hidden");
  scrolling = false;
  pendingScroll = null;
  pngUntil = 0;
  selectingTab = null;
  tabImage = null;
  screen.inert = false;
  scrollStatus.classList.add("hidden");
  clearViewerClipboard();
  document.querySelectorAll(".click-feedback").forEach((marker) => marker.remove());
  return ++viewerGeneration;
}
function clickFeedback(point) {
  const marker = document.createElement("span");
  marker.className = "click-feedback";
  placeOnScreen(marker, point);
  return marker;
}
function placeOnScreen(marker, point) {
  const wrap = screen.parentElement;
  if (!marker.isConnected) wrap.append(marker);
  const rect = screen.getBoundingClientRect(), parent = wrap.getBoundingClientRect();
  marker.style.left = `${rect.left - parent.left + wrap.scrollLeft + point.x * rect.width / screen.naturalWidth}px`;
  marker.style.top = `${rect.top - parent.top + wrap.scrollTop + point.y * rect.height / screen.naturalHeight}px`;
}
function finishClickFeedback(marker, success, viewer, actor) {
  if (!marker) return;
  if (!viewing || manualActive || viewer !== viewerGeneration || actor !== actorGeneration) { marker.remove(); return; }
  marker.classList.add(success ? "success" : "failure");
  marker.textContent = success ? "✓" : "×";
  setTimeout(() => marker.remove(), 900);
}
let pointerStart = null, wheelPending = null, wheelTimer = null;
let pendingClick = null;
function pointerPath() {
  if (!panel?.personal) return null;
  const profile = profiles.find(p => profileLocator(p) === viewing);
  return profile?.engine === "camoufox" ? `/ext/profiles/${enc(profile.profile_id)}/viewer-pointer` : null;
}
function flushClick() {
  const click = pendingClick;
  if (!click) return;
  pendingClick = null;
  clearTimeout(click.timer);
  act("POST", page("click-at"), { ...click.point, viewer: true }, click.marker);
}
function viewerClick(start) {
  const { point, button, path } = start;
  if (!path) {
    act("POST", page("click-at"), { ...point, viewer: true }, clickFeedback(point));
    return;
  }
  if (start.second && pendingClick) {
    const first = pendingClick;
    clearTimeout(first.timer);
    pendingClick = null;
    first.marker.textContent = "2";
    act("POST", path, { kind: "double", ...first.point }, first.marker);
    return;
  }
  flushClick();
  const marker = clickFeedback(point);
  if (button === 0) {
    pendingClick = { ...start, marker, timer: setTimeout(flushClick, 450) };
  } else {
    act("POST", path, { kind: button === 1 ? "middle" : "right", ...point }, marker);
  }
}
function screenPoint(e) {
  const rect = screen.getBoundingClientRect();
  if (!rect.width || !rect.height || !screen.naturalWidth || !screen.naturalHeight) return null;
  return {
    x: Math.max(0, Math.min(screen.naturalWidth - 1, (e.clientX - rect.left) * screen.naturalWidth / rect.width)),
    y: Math.max(0, Math.min(screen.naturalHeight - 1, (e.clientY - rect.top) * screen.naturalHeight / rect.height)),
  };
}
function flushWheel() {
  clearTimeout(wheelTimer); wheelTimer = null;
  const pending = wheelPending; wheelPending = null;
  if (pending && pending.viewer === viewerGeneration && !manualActive && viewing) {
    act("POST", pending.path, pending.body);
  }
}
screen.addEventListener("dragstart", (e) => e.preventDefault());
screen.addEventListener("pointerdown", (e) => {
  const path = pointerPath();
  if (manualActive || !viewing || e.button > 2 || (e.button !== 0 && !path)) return;
  const point = screenPoint(e);
  if (!point) return;
  e.preventDefault(); screen.focus(); screen.setPointerCapture(e.pointerId);
  flushWheel();
  const second = e.button === 0 && pendingClick &&
    Math.hypot(e.clientX - pendingClick.clientX, e.clientY - pendingClick.clientY) < 5;
  if (second) clearTimeout(pendingClick.timer);
  else flushClick();
  pointerStart = { point, path, second, button: e.button, clientX: e.clientX, clientY: e.clientY, viewer: viewerGeneration, id: e.pointerId };
});
screen.addEventListener("pointerup", (e) => {
  const start = pointerStart; pointerStart = null;
  if (!start || start.id !== e.pointerId || start.viewer !== viewerGeneration || manualActive || !viewing) return;
  const end = screenPoint(e);
  if (!end) return;
  if (Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) >= 4) {
    if (start.button !== 0) return;
    act("POST", page("gesture"), { kind: "drag", ...start.point, endX: end.x, endY: end.y });
  } else {
    viewerClick(start);
  }
});
for (const event of ["contextmenu", "auxclick"]) {
  screen.addEventListener(event, e => { if (pointerPath()) e.preventDefault(); });
}
screen.addEventListener("pointercancel", () => { pointerStart = null; flushClick(); });
screen.addEventListener("wheel", (e) => {
  if (manualActive || !viewing || e.ctrlKey || e.metaKey) return;
  const point = screenPoint(e);
  if (!point) return;
  e.preventDefault();
  flushClick();
  if (wheelPending && wheelPending.viewer !== viewerGeneration) flushWheel();
  const rect = screen.getBoundingClientRect();
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? rect.height : 1;
  if (!wheelPending) {
    const path = pointerPath();
    const body = { kind: "wheel", deltaX: 0, deltaY: 0 };
    if (!path) Object.assign(body, point);
    wheelPending = { viewer: viewerGeneration, path: path || page("gesture"), body };
  }
  wheelPending.body.deltaX = Math.max(-10000, Math.min(10000, wheelPending.body.deltaX + e.deltaX * unit * screen.naturalWidth / rect.width));
  const direction = profiles.find(p => profileLocator(p) === viewing)?.reverse_scroll ? -1 : 1;
  wheelPending.body.deltaY = Math.max(-10000, Math.min(10000, wheelPending.body.deltaY + direction * e.deltaY * unit * screen.naturalHeight / rect.height));
  if (!wheelTimer) wheelTimer = setTimeout(flushWheel, 40);
}, { passive: false });
let clipboardRequest = 0;
function clearViewerClipboard() {
  ++clipboardRequest;
  $("v-clipboard-value").value = "";
  $("v-clipboard-panel").classList.add("hidden");
}
async function readViewerClipboard(selection) {
  if (!viewing || manualActive) return;
  clearViewerClipboard();
  const request = clipboardRequest, actor = actorGeneration;
  const current = () => request === clipboardRequest && actor === actorGeneration && viewing && !manualActive;
  flushClick();
  flushWheel();
  await actionQueue;
  if (!current()) return;
  try {
    const { text } = await api("POST", page(selection ? "clipboard?selection=true" : "clipboard"));
    if (!current()) return;
    if (!text) { toast(t(selection ? "no_selection" : "empty_clipboard")); return; }
    if (selection && await copyText(text, actor)) {
      if (current()) toast(t("mcp_copied"));
      return;
    }
    if (!current()) return;
    const area = $("v-clipboard-value");
    area.value = text;
    area.setAttribute("aria-label", t("profile_clipboard"));
    $("v-clipboard-panel").classList.remove("hidden");
    area.select();
  } catch (e) { if (current() && e.status !== 401) toast(e.message, true); }
}
$("v-clipboard").onclick = () => readViewerClipboard(false);
$("v-clipboard-close").onclick = clearViewerClipboard;
$("v-clipboard-copy").onclick = async () => {
  const request = clipboardRequest, area = $("v-clipboard-value");
  const copied = await copyText(area.value);
  if (request !== clipboardRequest) return;
  if (!copied) { area.select(); return; }
  clearViewerClipboard();
  toast(t("mcp_copied"));
  screen.focus();
};
screen.addEventListener("keydown", (e) => {
  if (manualActive || !viewing || e.isComposing) return;
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "c") {
    e.preventDefault(); e.stopPropagation();
    readViewerClipboard(true);
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "a") {
    e.preventDefault(); e.stopPropagation();
    act("POST", page("press"), { key: "ControlOrMeta+A" });
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const keys = ["Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"];
  if (keys.includes(e.key)) {
    e.preventDefault(); e.stopPropagation();
    act("POST", page("press"), { key: (e.shiftKey ? "Shift+" : "") + e.key });
  } else if (Array.from(e.key).length === 1) {
    e.preventDefault(); e.stopPropagation();
    act("POST", page("keyboard"), { text: e.key });
  }
});
screen.addEventListener("paste", (e) => {
  if (manualActive || !viewing) return;
  const text = e.clipboardData?.getData("text/plain");
  if (text) { e.preventDefault(); act("POST", page("keyboard"), { text }); }
});
$("v-type").onsubmit = (e) => {
  e.preventDefault();
  if (manualActive || !viewing) return;
  const text = $("v-text").value;
  if (!text) return;
  $("v-text").value = "";
  act("POST", page("keyboard"), { text });
};
document.querySelectorAll("[data-key]").forEach((b) => { b.onclick = () => act("POST", page("press"), { key: b.dataset.key }); });
