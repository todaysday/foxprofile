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
let frameSequence = 0, clickInFlight = null, refreshPending = false;
async function displayFrame(response, viewer, sequence) {
  const frame = await response.blob();
  if (viewer !== viewerGeneration || sequence !== frameSequence || manualActive || !viewing) return;
  syncPageScroll(response.headers.get("X-Viewer-Scroll"));
  const [x, y] = (response.headers.get("X-Viewer-Cursor") || "").split(",").map(Number);
  showPointer({ x, y });
  const url = URL.createObjectURL(frame);
  $("v-screen").src = url;
  if (shotUrl) URL.revokeObjectURL(shotUrl);
  shotUrl = url;
}
async function updateScreen(withTabs) {
  if (!viewing || manualActive || clickInFlight === viewerGeneration || document.hidden) return;
  if (shotInFlight === viewerGeneration) {
    if (withTabs) refreshPending = true;
    return;
  }
  const viewer = viewerGeneration, sequence = ++frameSequence;
  shotInFlight = viewer;
  refreshPending = false;
  try {
    const res = await api("GET", page("screenshot"), undefined, { raw: true, frame: true });
    await displayFrame(res, viewer, sequence);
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
  const active = tabs.find((x) => x.active);
  if (active && document.activeElement !== $("v-url")) $("v-url").value = active.url;
  $("v-tabs").replaceChildren(...tabs.map(tab => {
    const title = tab.title || tab.url;
    const select = h("button", { class: tab.active ? "active" : "", title: tab.url,
      onclick: () => {
        if (viewer !== viewerGeneration) return;
        advanceViewerGeneration({ keepPointer: true });
        act("POST", page(`tabs/${tab.index}/select`));
      } }, title);
    if (tabs.length < 2) return select;
    const label = t("close_tab", { name: title });
    const close = h("button", { type: "button", class: "tab-close", title: label,
      "aria-label": label, onclick: () => closeViewerTab(tabs, tab.index, viewer) }, "×");
    return h("div", { class: "viewer-tab" }, select, close);
  }));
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
  flushWheel();
  const viewer = viewerGeneration, actor = actorGeneration;
  if (path.endsWith("/keyboard") && pendingText?.viewer === viewer && pendingText.actor === actor && pendingText.body.text.length + body.text.length <= 20000) {
    pendingText.body.text += body.text;
    return actionQueue;
  }
  pendingText = path.endsWith("/keyboard") ? { viewer, actor, body } : null;
  const text = pendingText;
  actionQueue = actionQueue.then(async () => {
    if (pendingText === text) pendingText = null;
    if (!viewing || manualActive || viewer !== viewerGeneration || actor !== actorGeneration) { feedback?.remove(); return; }
    const click = path.endsWith("/click-at");
    if (click) { clickInFlight = viewer; refreshPending = false; }
    const sequence = ++frameSequence;
    try {
      stopTracking = panel?.trackCursor?.(showPointer);
      const response = await api(method, path, body, { raw: click, frame: click });
      finishClickFeedback(feedback, true, viewer, actor);
      if (click && response.headers.get("content-type")?.startsWith("image/")) {
        await displayFrame(response, viewer, sequence);
        if (viewer === viewerGeneration) void updateTabs().catch(() => {});
        return;
      }
      const result = click ? await response.json() : response;
      if (viewer === viewerGeneration && body?.viewer && result?.menu) {
        showViewerOptions(result.menu, body);
        return;
      }
    } catch (e) { finishClickFeedback(feedback, false, viewer, actor); if (e.status !== 401) toast(e.message, true); }
    finally {
      stopTracking?.();
      stopTracking = null;
      if (click && clickInFlight === viewer) clickInFlight = null;
    }
    if (viewer === viewerGeneration) void updateScreen(true);
  });
  return actionQueue;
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
screen.addEventListener("load", drawPointer);
new ResizeObserver(drawPointer).observe(screen);

let syncedTop = 0, scrolling = false;

function syncPageScroll(header) {
  if (scrolling) return;
  const [top, height, total] = (header || "").split(",").map(Number);
  if (!(height > 0 && total > height && top >= 0)) {
    rail.classList.add("hidden");
    return;
  }
  rail.setAttribute("aria-label", document.documentElement.lang === "vi" ? "Cuộn trang" : "Scroll page");
  rail.classList.remove("hidden");
  spacer.style.height = Math.min(1000000, 100 * total / height) + "%";
  rail.scrollTop = top / (total - height) * (rail.scrollHeight - rail.clientHeight);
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
  const fraction = Math.min(1, Math.max(0, syncedTop / max));
  act("POST", page("evaluate"), { script: `() => {
    const root = document.scrollingElement;
    if (root) root.scrollTo({top: Math.round((root.scrollHeight - root.clientHeight) * ${fraction}), behavior: "instant"});
  }` });
});

function advanceViewerGeneration({ keepPointer = false } = {}) {
  stopTracking?.();
  stopTracking = null;
  if (!keepPointer) showPointer(null);
  rail.classList.add("hidden");
  scrolling = false;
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
  if (e.button !== 0 || manualActive || !viewing) return;
  const point = screenPoint(e);
  if (!point) return;
  e.preventDefault(); screen.focus(); screen.setPointerCapture(e.pointerId);
  pointerStart = { point, clientX: e.clientX, clientY: e.clientY, viewer: viewerGeneration, id: e.pointerId };
});
screen.addEventListener("pointerup", (e) => {
  const start = pointerStart; pointerStart = null;
  if (!start || start.id !== e.pointerId || start.viewer !== viewerGeneration || manualActive || !viewing) return;
  const end = screenPoint(e);
  if (!end) return;
  if (Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) >= 4) {
    act("POST", page("gesture"), { kind: "drag", ...start.point, endX: end.x, endY: end.y });
  } else {
    act("POST", page("click-at"), { ...start.point, viewer: true }, clickFeedback(start.point));
  }
});
screen.addEventListener("pointercancel", () => { pointerStart = null; });
screen.addEventListener("wheel", (e) => {
  if (manualActive || !viewing || e.ctrlKey || e.metaKey) return;
  const point = screenPoint(e);
  if (!point) return;
  e.preventDefault();
  if (wheelPending && wheelPending.viewer !== viewerGeneration) flushWheel();
  const rect = screen.getBoundingClientRect();
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? rect.height : 1;
  if (!wheelPending) wheelPending = { viewer: viewerGeneration, path: page("gesture"), body: { kind: "wheel", ...point, deltaX: 0, deltaY: 0 } };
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
