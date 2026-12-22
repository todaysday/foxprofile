"""Exercise the ordinary Viewer in an isolated browser with a fake API."""

import os
from pathlib import Path

import pytest


@pytest.fixture
def viewer():
    playwright = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1]
    html = (root / "src/web/index.html").read_text()
    assets = root / "foxprofile_ext/assets"
    html = html.replace(
        '<script src="/assets/ext/panel-viewer.js"></script>',
        "<script>" + (assets / "panel-viewer.js").read_text() + "</script>",
    ).replace(
        '<link rel="stylesheet" href="/assets/ext/panel-viewer.css">',
        "<style>" + (assets / "panel-viewer.css").read_text() + "</style>",
    )
    html = html.split("(async () => {\n  applyI18n();")[0] + "</script></body></html>"
    with playwright.sync_playwright() as runner:
        options = {"headless": True, "ignore_default_args": ["--hide-scrollbars"]}
        if os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
        try:
            browser = runner.chromium.launch(**options)
        except playwright.Error as error:
            if "Executable doesn't exist" in str(error):
                pytest.skip("Install isolated Playwright Chromium for Viewer checks")
            raise
        page = browser.new_page(viewport={"width": 800, "height": 700})
        page.set_content(html)
        page.evaluate("""() => {
          window.requests = [];
          window.fetch = async (url, options = {}) => {
            const action = url.split('/').pop();
            if (options.method === 'POST') requests.push({action, body: JSON.parse(options.body)});
            if (action === 'screenshot') return new Response(
              '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900"/>',
              {headers: {'Content-Type': 'image/svg+xml'}});
            return new Response(JSON.stringify(action === 'tabs' ? {tabs: []} : {}),
              {headers: {'Content-Type': 'application/json'}});
          };
          openViewer({name: 'Fixture'});
        }""")
        page.wait_for_function("document.querySelector('#v-screen').naturalWidth === 1200")
        yield page
        browser.close()


def test_viewer_input_orders_actions_and_preserves_local_fields(viewer):
    page = viewer
    screen = page.locator("#v-screen")
    screen.click(position={"x": 20, "y": 20})
    page.keyboard.type("a")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Control+A")
    page.evaluate("""() => document.querySelector('#v-screen').dispatchEvent(
      new KeyboardEvent('keydown', {key: 'a', metaKey: true, bubbles: true, cancelable: true}))""")
    page.evaluate("""() => {
      const data = new DataTransfer(); data.setData('text/plain', 'héllo');
      document.querySelector('#v-screen').dispatchEvent(new ClipboardEvent('paste',
        {bubbles: true, cancelable: true, clipboardData: data}));
    }""")
    box = screen.bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + 20)
    page.mouse.wheel(0, 20)
    page.mouse.wheel(0, 30)
    page.wait_for_function("requests.some(r => r.action === 'gesture' && r.body.kind === 'wheel')")
    actions = page.evaluate("requests")
    assert [item["action"] for item in actions[:6]] == [
        "click-at",
        "keyboard",
        "press",
        "press",
        "press",
        "keyboard",
    ]
    assert actions[1]["body"] == {"text": "a"}
    assert actions[2]["body"] == {"key": "Shift+Tab"}
    assert actions[3]["body"] == {"key": "ControlOrMeta+A"}
    assert actions[4]["body"] == {"key": "ControlOrMeta+A"}
    assert actions[5]["body"] == {"text": "héllo"}
    wheels = [item["body"] for item in actions if item["action"] == "gesture"]
    assert all(item["kind"] == "wheel" and abs(item["deltaY"]) <= 10000 for item in wheels)
    assert sum(item["deltaY"] for item in wheels) > 0
    page.locator("#v-url").fill("local input")
    assert page.locator("#v-url").input_value() == "local input"
    page.mouse.move(box["x"] + 20, box["y"] + 20)
    page.mouse.down()
    page.mouse.move(box["x"] + 80, box["y"] + 80)
    page.mouse.up()
    page.wait_for_function("requests.some(r => r.action === 'gesture' && r.body.kind === 'drag')")
    drag = page.evaluate(
        "requests.find(r => r.action === 'gesture' && r.body.kind === 'drag').body"
    )
    assert drag["endX"] > drag["x"] and drag["endY"] > drag["y"]


def test_click_feedback_tracks_queued_results_and_viewer_close(viewer):
    page = viewer
    page.evaluate("""() => {
      const original = window.fetch;
      window.resolvers = [];
      window.fetch = (url, options) => url.endsWith('/click-at')
        ? new Promise(resolve => resolvers.push(resolve)) : original(url, options);
    }""")
    screen = page.locator("#v-screen")
    screen.click(position={"x": 40, "y": 50})
    screen.click(position={"x": 100, "y": 110})
    markers = page.locator(".click-feedback")
    assert markers.count() == 2
    box = screen.bounding_box()
    marker = markers.nth(0).bounding_box()
    assert abs(marker["x"] + marker["width"] / 2 - box["x"] - 40) < 2
    assert abs(marker["y"] + marker["height"] / 2 - box["y"] - 50) < 2
    assert markers.nth(0).inner_text() == ""
    page.wait_for_function("resolvers.length === 1")
    page.evaluate(
        "resolvers[0](new Response('{}', {headers: {'Content-Type': 'application/json'}}))"
    )
    page.wait_for_function("document.querySelector('.click-feedback.success')")
    page.wait_for_function("resolvers.length === 2")
    page.evaluate(
        "resolvers[1](new Response(JSON.stringify({detail:'failed'}), {status: 500, headers: {'Content-Type': 'application/json'}}))"
    )
    page.wait_for_function("document.querySelector('.click-feedback.failure')")
    assert markers.nth(0).inner_text() == "✓"
    assert markers.nth(1).inner_text() == "×"
    page.wait_for_function("!document.querySelector('.click-feedback')")
    screen.click(position={"x": 40, "y": 50})
    page.wait_for_function("resolvers.length === 3")
    page.evaluate("closeViewer()")
    page.wait_for_function("!document.querySelector('.click-feedback')")
    page.evaluate(
        "resolvers[2](new Response('{}', {headers: {'Content-Type': 'application/json'}}))"
    )
    assert markers.count() == 0


def test_viewer_click_displays_response_without_second_screenshot(viewer):
    viewer.evaluate("""() => {
      clearInterval(viewTimer);
      const original = window.fetch;
      window.framesRequested = 0;
      window.fetch = (url, opts) => {
        if (url.endsWith('/screenshot')) ++window.framesRequested;
        if (url.endsWith('/click-at') && opts.headers.Accept.includes('image/webp')) {
          return Promise.resolve(new Response(
            '<svg xmlns="http://www.w3.org/2000/svg" width="660" height="440"/>',
            {headers: {'Content-Type': 'image/svg+xml'}}));
        }
        return original(url, opts);
      };
    }""")
    viewer.locator("#v-screen").click(position={"x": 32, "y": 42})
    viewer.wait_for_function("document.querySelector('#v-screen').naturalWidth === 660", timeout=3000)
    assert viewer.evaluate("framesRequested") == 0


def test_remote_page_scrollbar(viewer):
    viewer.evaluate("""() => {
      clearInterval(viewTimer);
      syncPageScroll("1000,500,2500");
    }""")
    bar = viewer.locator("#v-page-scroll")
    assert bar.is_visible()
    assert bar.evaluate("e => e.scrollTop / (e.scrollHeight - e.clientHeight)") == pytest.approx(0.5, abs=0.01)
    viewer.wait_for_timeout(150)
    assert not viewer.evaluate("requests.length")
    bar.focus()
    viewer.keyboard.press("End")
    viewer.wait_for_function("requests.some(r => r.action === 'evaluate')", timeout=3500)
    actions = viewer.evaluate("requests.filter(r => r.action === 'evaluate')")
    assert len(actions) == 1
    assert "* 1)" in actions[0]["body"]["script"]
    viewer.evaluate('syncPageScroll("0,600,600")')
    assert bar.is_hidden()
    viewer.evaluate('syncPageScroll("0,600,1600"); advanceViewerGeneration()')
    assert bar.is_hidden()


def test_pointer_survives_tab_switch_and_clears_on_exit(viewer):
    viewer.evaluate("""() => {
        clearInterval(viewTimer);
        showPointer({x: 360, y: 220});
    }""")
    pointer = viewer.locator(".viewer-cursor")
    before = pointer.bounding_box()
    assert before
    viewer.evaluate("advanceViewerGeneration({ keepPointer: true })")
    assert pointer.bounding_box() == before
    viewer.evaluate("closeViewer()")
    assert pointer.count() == 0


def test_reverse_scroll_only_changes_vertical_wheel_for_current_profile(viewer):
    viewer.locator("#v-screen").hover()
    for index, direction in enumerate((-1, 1)):
        viewer.evaluate("""reverse => {
          profiles = [{name: "Other", reverse_scroll: !reverse},
                      {name: "Fixture", reverse_scroll: reverse}];
        }""", direction < 0)
        viewer.mouse.wheel(10, 35)
        viewer.wait_for_function("i => requests.filter(r => r.action === 'gesture').length > i", arg=index)
        body = viewer.evaluate("requests.filter(r => r.action === 'gesture').at(-1).body")
        assert body["deltaX"] > 0
        assert body["deltaY"] * direction > 0
