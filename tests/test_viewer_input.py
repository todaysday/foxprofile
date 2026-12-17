"""Exercise the ordinary Viewer in an isolated browser with a fake API."""

import os
from pathlib import Path

import pytest


@pytest.fixture
def viewer():
    playwright = pytest.importorskip("playwright.sync_api")
    html = (Path(__file__).resolve().parents[1] / "src/web/index.html").read_text()
    html = html.split("(async () => {\n  applyI18n();")[0] + "</script></body></html>"
    with playwright.sync_playwright() as runner:
        options = {"headless": True}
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
