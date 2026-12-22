// Poll only while an ordinary Viewer click is awaiting its response.
export function withViewerCursor(ctx, request) {
  return async function viewerRequest(method, path, body, options) {
    if (method !== "POST" || !body?.viewer || !path.endsWith("/page/click-at")) {
      return request(method, path, body, options);
    }
    const profile = ctx.profile();
    if (profile?.engine !== "camoufox" || !profile.profile_id) {
      return request(method, path, body, options);
    }
    const screen = ctx.$("v-screen"), wrap = screen.parentElement;
    const marker = wrap.querySelector(".click-feedback:not(.success):not(.failure)");
    if (!marker) return request(method, path, body, options);

    const cursor = document.createElement("span");
    cursor.className = "viewer-cursor";
    cursor.setAttribute("aria-hidden", "true");
    const controller = new AbortController();
    const signal = controller.signal;
    let pending = false;
    const timer = setInterval(sample, 1000);
    const observer = new MutationObserver(() => { if (!marker.isConnected) stop(); });
    observer.observe(wrap, { childList: true });

    function stop() {
      clearInterval(timer);
      observer.disconnect();
      controller.abort();
      cursor.remove();
    }
    async function sample() {
      if (pending || document.hidden || !screen.naturalWidth) return;
      pending = true;
      try {
        const point = await request("GET", "/ext/profiles/" + encodeURIComponent(profile.profile_id) +
          "/viewer-cursor", undefined, { signal });
        if (signal.aborted || !marker.isConnected) return;
        if (!Number.isFinite(point?.x) || !Number.isFinite(point?.y) ||
            point.x < 0 || point.y < 0 || point.x >= screen.naturalWidth || point.y >= screen.naturalHeight) {
          cursor.remove();
          return;
        }
        const rect = screen.getBoundingClientRect(), parent = wrap.getBoundingClientRect();
        cursor.style.left = (rect.left - parent.left + wrap.scrollLeft + point.x * rect.width / screen.naturalWidth) + "px";
        cursor.style.top = (rect.top - parent.top + wrap.scrollTop + point.y * rect.height / screen.naturalHeight) + "px";
        if (!cursor.isConnected) wrap.append(cursor);
      } catch {
        stop();
      } finally {
        pending = false;
      }
    }
    try {
      return await request(method, path, body, options);
    } finally {
      stop();
    }
  };
}
