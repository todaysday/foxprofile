// Fast commands get their pointer with the frame. Sample longer commands once per second.
export function trackViewerCursor(profile, request, show) {
  if (profile?.engine !== "camoufox" || !profile.profile_id) return;
  const path = "/ext/profiles/" + encodeURIComponent(profile.profile_id) + "/viewer-cursor";
  const controller = new AbortController();
  const { signal } = controller;
  let pending = false;
  const timer = setInterval(async () => {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const point = await request("GET", path, undefined, { signal });
      if (!signal.aborted) show(point);
    } catch {
      stop();
    } finally {
      pending = false;
    }
  }, 1000);
  function stop() {
    clearInterval(timer);
    controller.abort();
  }
  return stop;
}
