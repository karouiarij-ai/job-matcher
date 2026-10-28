"""Draws the app icons (PWA, Apple touch icon, favicon) with the brand font.

The icon is the lowercase "k" of the wordmark in white on the cobalt of the
theme, with a turquoise dot: the same two colors as the app. Chromium renders
it with the bundled Bricolage Grotesque, so no font has to be installed.

    python tools/icons/make_icons.py        # from the frontend folder

Writes public/icons/*.png and public/favicon.ico. Needs Playwright and Pillow.
"""
import asyncio
import base64
import io
import pathlib

from PIL import Image
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
FONT = ROOT / "node_modules/@fontsource-variable/bricolage-grotesque/files/bricolage-grotesque-latin-opsz-normal.woff2"
OUT = ROOT / "public/icons"

COBALT = "#2e5bb0"     # primary 40
TURQUOISE = "#71d6d6"  # tertiary 80

# safe: the share of the side the glyph may use. Maskable icons are cropped to
# a circle by Android, so their content stays inside the central 80 %.
VARIANTS = [
    ("icon-192.png", 192, 0.92, 0.22),
    ("icon-512.png", 512, 0.92, 0.22),
    ("maskable-512.png", 512, 0.66, 0.0),
    ("apple-touch-icon.png", 180, 0.86, 0.0),
    ("favicon-48.png", 48, 1.0, 0.2),
]


# Inlined: a page opened with set_content cannot load a file:// font.
FONT_URL = "data:font/woff2;base64," + base64.b64encode(FONT.read_bytes()).decode()


def page(size: int, safe: float, radius: float) -> str:
    glyph = size * 0.78 * safe
    return f"""<!doctype html><html><head><style>
      @font-face {{ font-family: B; src: url('{FONT_URL}') format('woff2'); font-weight: 200 800; }}
      html, body {{ margin: 0; background: transparent; }}
      .tile {{ width: {size}px; height: {size}px; border-radius: {radius * 100}%; background: {COBALT};
               display: grid; place-items: center; position: relative; overflow: hidden; }}
      .k {{ font: 800 {glyph}px/1 B; color: #fff; letter-spacing: -0.04em;
            font-variation-settings: 'opsz' 96; transform: translate({-glyph * 0.09}px, {-glyph * 0.05}px); }}
      .dot {{ position: absolute; width: {glyph * 0.16}px; height: {glyph * 0.16}px; border-radius: 50%;
              background: {TURQUOISE}; left: calc(50% + {glyph * 0.27}px); top: calc(50% + {glyph * 0.15}px); }}
    </style></head><body><div class="tile"><span class="k">k</span><span class="dot"></span></div></body></html>"""


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 600, "height": 600})
        tab = await ctx.new_page()
        for name, size, safe, radius in VARIANTS:
            await tab.set_content(page(size, safe, radius))
            await tab.evaluate("document.fonts.load('800 40px B').then(() => document.fonts.ready)")
            png = await tab.locator(".tile").screenshot(omit_background=True)
            (OUT / name).write_bytes(png)
            print("wrote", name)
        await browser.close()
    fav = Image.open(io.BytesIO((OUT / "favicon-48.png").read_bytes()))
    fav.save(ROOT / "public/favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    (OUT / "favicon-48.png").unlink()
    print("wrote favicon.ico")


if __name__ == "__main__":
    asyncio.run(main())
