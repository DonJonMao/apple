"""Check three different real review IDs even after the original action disappears."""

from ui import os, record, repeat, sync_playwright

with sync_playwright() as api:
    browser = api.chromium.launch(
        executable_path=os.environ["CHROME"], headless=True, args=["--no-sandbox"]
    )
    for k in ["normal", "same"]:
        record(browser, k, repeat)
    browser.close()
