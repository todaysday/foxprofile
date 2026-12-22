import base64
import io
import os
import unittest

from PIL import Image

from src.services.browser.control import ControlError, PageController


@unittest.skipUnless(os.getenv("VIEWER_BROWSER"), "requires a Playwright browser executable")
class ViewerSelectTest(unittest.IsolatedAsyncioTestCase):
    async def test_viewer_click_and_selection(self):
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            browser = await getattr(pw, os.getenv("VIEWER_ENGINE", "chromium")).launch(
                executable_path=os.environ["VIEWER_BROWSER"]
            )
            page = await browser.new_page(device_scale_factor=2)
            await page.set_content("""
                <select onchange="this.dataset.changed=true">
                <option>A</option><option>B</option><option disabled>C</option></select>
                <button onclick="this.textContent='clicked'">test</button>""")
            control = PageController(page.context)
            select = page.locator("select")
            box = await select.bounding_box()
            point = dict(x=box["x"] + 5, y=box["y"] + 5, viewer=True)
            menu = (await control.click_at(**point))["menu"]
            self.assertEqual(menu["options"][1]["label"], "B")
            self.assertTrue(menu["options"][2]["disabled"])
            await control.click_at(**point, menu_id=menu["id"], option_index=1)
            self.assertEqual(await select.input_value(), "B")
            self.assertEqual(await select.get_attribute("data-changed"), "true")
            menu = (await control.click_at(**point))["menu"]
            await select.evaluate("s => s.options[0].label = 'changed'")
            with self.assertRaises(ControlError):
                await control.click_at(**point, menu_id=menu["id"], option_index=0)
            box = await page.locator("button").bounding_box()
            result = await control.click_at(
                box["x"] + 4, box["y"] + 5, viewer=True, include_frame=True
            )
            frame = base64.b64decode(result["webp_base64"])
            with Image.open(io.BytesIO(frame), formats=["WEBP"]) as image:
                image.load()
                self.assertEqual(image.size, (1280, 720))
            self.assertIn(b"VP8 ", frame)
            self.assertEqual(await page.locator("button").inner_text(), "clicked")
            await browser.close()
