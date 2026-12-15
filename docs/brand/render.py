"""Render the brand SVGs to the PNGs Home Assistant shows (needs Playwright).

Run from the repository root: python docs/brand/render.py
"""

from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

SRC = Path(__file__).parent
OUT = SRC.parent.parent / "custom_components" / "hometable" / "brand"
JOBS = [("icon", 256), ("logo", 128), ("dark_logo", 128)]


def trim(path: Path) -> None:
    """Crop transparent edges, as the brands guidelines ask."""
    image = Image.open(path)
    image.crop(image.getbbox()).save(path)


with sync_playwright() as p:
    browser = p.chromium.launch()
    for name, height in JOBS:
        svg = (SRC / f"{name}.svg").read_text()
        for suffix, scale in (("", 1), ("@2x", 2)):
            page = browser.new_page(device_scale_factor=scale * height / 256)
            page.set_content(f"<body style='margin:0;background:transparent'>{svg}</body>")
            target = OUT / f"{name}{suffix}.png"
            page.locator("svg").screenshot(path=str(target), omit_background=True)
            if name != "icon":
                trim(target)
            page.close()
    browser.close()
