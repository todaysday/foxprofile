// Only this Viewer is suspended; browser and agent lifetimes remain independent.
export function createManualViewer(ctx) {
  const { h, t, $ } = ctx;
  const open = h("button", { class: "btn btn-line", type: "button", id: "manual-open" });
  const back = h("button", { class: "btn btn-line hidden", type: "button", id: "manual-back" });
  const status = h("span", { role: "status", id: "manual-status" });
  const host = h("div", { id: "manual-screen", class: "hidden" });
  const bar = h("div", { class: "manual-bar" }, open, back, status);
  $("v-tabs").after(bar);
  bar.after(host);
  let generation = 0, current = null, closing = null, timer = null;
  function labels() { open.textContent = t("manual_open"); back.textContent = t("manual_back"); }
  labels();
  function disconnect(session) {
    if (session?.rfb) { session.rfb.viewOnly = true; session.rfb.disconnect(); }
  }
  function suspend(value) {
    ctx.suspend(value);
    $("v-screen").parentElement.classList.toggle("hidden", value);
    $("v-type").classList.toggle("hidden", value);
    $("v-tabs").classList.toggle("hidden", value);
    $("v-nav").inert = value;
    for (const id of ["v-back", "v-reload", "v-newtab"]) $(id).disabled = value;
    host.classList.toggle("hidden", !value);
    open.classList.toggle("hidden", value);
    back.classList.toggle("hidden", !value);
  }
  function close(restore = true, intent = "automatic") {
    if (closing) {
      const version = generation;
      return closing.then(() => {
        if (!restore && version === generation) suspend(false);
      });
    }
    if (!current) {
      if (host.classList.contains("hidden")) return Promise.resolve();
      ++generation;
      suspend(false);
      return restore ? ctx.resume() : Promise.resolve();
    }
    const version = ++generation, operation = current;
    current = null; clearInterval(timer); timer = null;
    back.disabled = true;
    if (intent === "lost") host.replaceChildren();
    if (operation.session?.rfb) operation.session.rfb.viewOnly = true;
    const cleanup = (async () => {
      let session = operation.session;
      try {
        session ||= await operation.opening;
        await operation.request("DELETE", `/ext/manual-sessions/${encodeURIComponent(session.session_id)}`, { browser_run_id: session.browser_run_id });
        if (version === generation && intent === "back") status.textContent = t("manual_disconnected");
      } catch (error) {
        if (version === generation && error.status !== 401) status.textContent = error.message;
      } finally {
        disconnect(session);
        if (version === generation) {
          host.replaceChildren();
          back.disabled = false; open.disabled = false;
          if (intent === "lost") {
            open.classList.remove("hidden");
          } else {
            suspend(false);
            if (restore) await ctx.resume();
          }
        }
      }
    })();
    closing = cleanup;
    void cleanup.finally(() => { if (closing === cleanup) closing = null; });
    return cleanup;
  }
  const maxRetries = 3;
  async function start(retry = null) {
    if (current || closing) return;
    const profile = ctx.profile();
    if (!profile || profile.engine !== "camoufox" || profile.state !== "running") { status.textContent = t("manual_unsupported"); return; }
    const version = ++generation;
    const operation = { stayManual: !host.classList.contains("hidden"), request: ctx.scopedRequest(), session: null, opening: null };
    const active = () => version === generation;
    async function end(message, next = null) {
      if (!active()) return;
      status.textContent = message;
      const cleanup = close(true, operation.stayManual ? "lost" : "automatic");
      const retryVersion = generation;
      await cleanup;
      if (!next || next.attempt > maxRetries || retryVersion !== generation) return;
      status.textContent = t("manual_reconnecting") + " " + next.attempt + "/" + maxRetries;
      setTimeout(() => {
        if (retryVersion === generation && ctx.profile()?.profile_id === profile.profile_id) {
          void start(next);
        }
      }, next.delay);
    }
    function nextRetry() {
      return retry && { ...retry, attempt: retry.attempt + 1 };
    }
    current = operation;
    open.disabled = true; status.textContent = t("working"); suspend(true); back.disabled = false;
    try {
      operation.opening = operation.request("POST", `/ext/profiles/${encodeURIComponent(profile.profile_id)}/manual-sessions`, {});
      const session = await operation.opening;
      operation.session = session;
      if (version !== generation) return;
      if (retry && retry.run !== session.browser_run_id) throw new Error(t("manual_disconnected"));
      const url = new URL(session.websocket_path, location.origin);
      if (url.origin !== location.origin || url.search || url.hash || url.pathname !== `/api/v1/ext/manual-sessions/${encodeURIComponent(session.session_id)}/ws`) throw new Error(t("manual_error"));
      const frame = h("iframe", { title: "noVNC", allowfullscreen: true, src: "/assets/ext/novnc/frame.html" });
      frame.addEventListener("manualready", async () => {
        if (!active()) return;
        try {
          const rfb = await frame.contentWindow.startManual(
            url.pathname, active,
            () => {
              if (!active()) return;
              retry = null;
              operation.stayManual = true;
              status.textContent = t("manual_connected");
            },
            delay => end(t("manual_disconnected"), delay === null ? nextRetry() :
              { run: session.browser_run_id, delay, attempt: 1 }),
            () => end(t("manual_error")),
          );
          if (active()) session.rfb = rfb;
          else rfb?.disconnect();
        } catch { end(t("manual_error"), nextRetry()); }
      }, { once: true });
      frame.onerror = () => end(t("manual_error"), nextRetry());
      host.replaceChildren(frame);
      let checking = false;
      timer = setInterval(async () => {
        if (checking) return;
        checking = true;
        try {
          const state = await operation.request("GET", `/ext/manual-sessions/${encodeURIComponent(session.session_id)}`);
          if (["closed", "closing", "recovering"].includes(state.state)) end(t("manual_disconnected"));
        } catch (error) {
          // A failed status check says nothing about the live RFB connection.
          if ([403, 404, 409, 410].includes(error.status)) end(t("manual_disconnected"));
        }
        finally { checking = false; }
      }, 2000);
    } catch (error) {
      const transient = error instanceof TypeError || error.status >= 500 ||
        [408, 429].includes(error.status) || error.code === "MANUAL_SESSION_BUSY";
      await end(error.message, transient ? nextRetry() : null);
    }
  }
  open.onclick = () => start();
  back.onclick = () => close(true, "back");
  return {
    start, close, labels,
    reset() {
      ++generation; clearInterval(timer); timer = null;
      disconnect(current?.session); current = null; closing = null;
      host.replaceChildren(); suspend(false); open.disabled = false; back.disabled = false; status.textContent = "";
    },
  };
}
