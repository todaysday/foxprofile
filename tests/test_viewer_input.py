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
    assert "top: 2000," in actions[0]["body"]["script"]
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


def test_scroll_track_click_is_isolated_from_remote_image(viewer):
    viewer.set_viewport_size({"width": 1353, "height": 760})
    viewer.evaluate("""() => {
      clearInterval(viewTimer);
      syncPageScroll("0,635,19345");
    }""")
    assert viewer.evaluate("imageWrap.scrollHeight === imageWrap.clientHeight")
    bar = viewer.locator("#v-page-scroll")
    box = bar.bounding_box()
    viewer.mouse.click(box["x"] + 10, box["y"] + box["height"] * 0.7)
    viewer.wait_for_function("requests.length > 0", timeout=3500)
    viewer.evaluate("actionQueue")
    actions = viewer.evaluate("requests")
    assert [item["action"] for item in actions] == ["evaluate"]
    script = actions[0]["body"]["script"]
    assert "scrollHeight" not in script
    assert "scrollTo" in script
    assert bar.is_visible()


def test_slow_frame_recovers_visible_image_after_scroll(viewer):
    viewer.evaluate("""async () => {
      clearInterval(viewTimer);
      const original = window.fetch;
      window.fetch = async (url, opts) => {
        if (url.endsWith('/screenshot')) {
          if (opts.headers.Accept) return new Response('timeout', {status: 500});
          return new Response('<svg xmlns="http://www.w3.org/2000/svg" width="777" height="400"/>',
            {headers: {'Content-Type': 'image/svg+xml'}});
        }
        if (url.endsWith('/evaluate') && opts.body.includes('root.scrollTop'))
          return new Response('{"result":[400,500,2500]}', {headers: {'Content-Type':'application/json'}});
        return original(url, opts);
      };
      syncPageScroll('0,500,2500');
    }""")
    viewer.locator("#v-page-scroll").focus()
    viewer.keyboard.press("PageDown")
    viewer.wait_for_function("document.querySelector('#v-screen').naturalWidth === 777", timeout=4000)
    assert viewer.evaluate("requests.map(r => r.action)") == ["evaluate"]
    assert viewer.evaluate("rail.scrollTop / (rail.scrollHeight - rail.clientHeight)") == pytest.approx(0.2, abs=0.01)


def test_personal_scroll_returns_frame_in_same_response(viewer):
    viewer.evaluate("""() => {
      clearInterval(viewTimer);
      profiles = [{profile_id:'abc',engine:'camoufox'}];
      viewing = 'id:abc';
      panel = {personal: true, request: async (method,path,body,options) => {
        requests.push({method,path,body});
        if (path.endsWith('/tabs')) return {tabs: []};
        return new Response('<svg xmlns="http://www.w3.org/2000/svg" width="666" height="400"/>',
          {headers: {'Content-Type': 'image/svg+xml', 'X-Viewer-Scroll': '2000,500,4500'}});
      }};
      syncPageScroll('0,500,2500');
    }""")
    viewer.locator("#v-page-scroll").focus()
    viewer.keyboard.press("End")
    viewer.wait_for_function("document.querySelector('#v-screen').naturalWidth === 666", timeout=4000)
    assert viewer.evaluate("requests[0]") == {
        "method": "POST", "path": "/ext/profiles/abc/viewer-scroll", "body": {"top": 2000}
    }
    assert not viewer.evaluate("requests.some(r => r.path.endsWith('/screenshot'))")
    assert viewer.locator(".viewer-scroll-status").is_hidden()
    assert viewer.evaluate("rail.scrollTop / (rail.scrollHeight - rail.clientHeight)") == pytest.approx(0.5, abs=0.01)


def test_tab_switch_accepts_next_click_before_frame_and_ignores_late_reply(viewer):
    viewer.evaluate("""async () => {
      clearInterval(viewTimer);
      const original = window.fetch;
      const tabsFor = active => ['First','Second','Third'].map((title,index) =>
        ({index,title,url:'https://example.org/'+index,active:index===active}));
      window.fetch = async (url, opts) => {
        requests.push(url.split('/page/')[1]);
        if (url.endsWith('/tabs/1/select')) await new Promise(resolve => window.releaseTab = resolve);
        if (url.endsWith('/screenshot')) return original(url,opts);
        return new Response(JSON.stringify({tabs: tabsFor(url.endsWith('/select') ? Number(url.split('/').at(-2)) : 0)}),
          {headers:{'Content-Type':'application/json'}});
      };
      await updateTabs();
    }""")
    viewer.get_by_role("button", name="Second", exact=True).click()
    viewer.wait_for_function("!!window.releaseTab")
    assert viewer.locator("#v-screen").evaluate("e => e.inert")
    viewer.get_by_role("button", name="Third", exact=True).click()
    assert viewer.locator("#v-tabs .active").inner_text() == "Third"
    viewer.evaluate("window.releaseTab()")
    viewer.wait_for_function("!document.querySelector('#v-screen').inert")
    assert viewer.locator("#v-tabs .active").inner_text() == "Third"
    assert viewer.evaluate("requests") == ["tabs", "tabs/1/select", "tabs/2/select", "screenshot"]


def test_camoufox_viewer_pointer_buttons_and_stationary_wheel(viewer):
    viewer.evaluate("""() => {
      clearInterval(viewTimer);
      profiles = [{profile_id:'abc',engine:'camoufox',reverse_scroll:true}];
      viewing = 'id:abc';
      window.manualStarts = 0;
      panel = {personal:true,manual:{start:()=>manualStarts++},request:async (method,path,body,options)=>{
        if (method === 'POST') requests.push({path,body});
        if (path.endsWith('/tabs')) return {tabs:[]};
        if (path.endsWith('/screenshot')) return fetch(path, {method:'GET'});
        const result = body?.kind === 'right' ? {native_popup:true} : {};
        return options.raw ? new Response(JSON.stringify(result)) : result;
      }};
    }""")
    screen = viewer.locator("#v-screen")
    screen.dblclick()
    viewer.wait_for_function("requests.length === 1")
    screen.click(button="middle")
    screen.click(button="right")
    viewer.wait_for_function("manualStarts === 1")
    viewer.mouse.wheel(0, 50)
    viewer.wait_for_function("requests.length >= 4")
    screen.click()
    viewer.wait_for_function("requests.length >= 5")
    calls = viewer.evaluate("requests")
    assert [r["body"].get("kind") for r in calls] == ["double", "middle", "right", "wheel", None]
    assert all(r["path"] == "/ext/profiles/abc/viewer-pointer" for r in calls[:4])
    assert calls[4]["path"].endswith("/click-at")
    assert set(calls[3]["body"]) == {"kind", "deltaX", "deltaY"}
    assert calls[3]["body"]["deltaY"] < 0
    screen.click()
    viewer.evaluate("advanceViewerGeneration()")
    viewer.wait_for_timeout(550)
    assert viewer.evaluate("requests.length") == 5

    # Second press starts within the interval but finishes after it.
    screen.hover()
    viewer.mouse.click(350, 280)
    viewer.wait_for_timeout(120)
    viewer.mouse.down()
    viewer.wait_for_timeout(480)
    viewer.mouse.up()
    viewer.wait_for_function("requests.length === 6", timeout=3000)
    assert viewer.evaluate("requests[5].body.kind") == "double"
