"""Exercise controls with CSS pixel sizes scaled; no rewriting product markup."""

import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from browser import app, web, read_issues, write
from f import setup, day, fill, inputs, _save_state
from record_navigation_browser import expected

# Scale explicit pixel font declarations in place, including future renders.
# Layout, widths, zoom, focus, input values and text stay under product control.
SCALE = """() => {
  const snapshots = [];
  const root = parseFloat(getComputedStyle(document.documentElement).fontSize);
  const apply = rules => {
    for (const rule of rules) {
      const value = rule.style?.fontSize;
      if (value && /^[0-9.]+px$/.test(value)) {
        const next = (parseFloat(value)*1.5)+'px';
        rule.style.setProperty('font-size',next,rule.style.getPropertyPriority('font-size'));
        snapshots.push([rule.selectorText,value,next]);
      }
      if (rule.cssRules) apply(rule.cssRules);
    }
  };
  for(const sheet of document.styleSheets){try{apply(sheet.cssRules)}catch(e){snapshots.push(['unavailable'])}}
  document.documentElement.style.setProperty('font-size',root*1.5+'px','important');
  return snapshots;
}"""


def run(b, width, root, scaled, known):
    directory = root / (str(width) + ("-150" if scaled else "-100"))

    def prepare(svc):
        result = setup(svc, "series")
        if known:
            _save_state(svc.repo, "2026-12-14T16:59:00+08:00", **inputs("A")["state"])
        return result

    with app(b, directory, width, prepare, day()) as c:
        c.open()
        primary = c.action("record-next").first
        first, second = [expected(c.session, 1, j)["set"] for j in (1, 2)]

        def size():
            return (
                c.row(first)
                .locator('[data-field="load_value"]')
                .evaluate("el=>parseFloat(getComputedStyle(el).fontSize)")
            )

        before = size()
        if scaled:
            c.proof["font_rules"] = {
                label: frame.evaluate(SCALE)
                for label, frame in [("host", c.page), ("training", c.frame)]
            }
        c.proof["before_px"] = before
        c.proof["after_px"] = size()
        if scaled:
            assert c.proof["after_px"] == before * 1.5
        c.top()
        c.mark("entry")
        primary.click()
        c.wait(lambda: c.frame.evaluate("document.activeElement.dataset.set") == first)
        c.mark("first")
        fill(c, 1, 1, 5, 12)
        assert c.frame.evaluate("document.activeElement.dataset.set") == second
        btn = c.action("complete-set", second)
        if known:
            assert "重点核对" in c.row(second).inner_text()
        box = c.row(second).locator('[data-field="load_value"]').bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width
        c.proof["automatic_focus_box"] = box
        c.proof["automatic_button_box"] = btn.bounding_box()
        c.page.set_viewport_size({"width": width, "height": 514})
        rest = c.row(second).locator('[data-field="rest_recorded_s"]')
        rest.click()
        rest.fill("185")
        c.mark("reduced-height")
        c.proof["rest_box_514"] = rest.bounding_box()
        assert rest.evaluate("e=>e===document.activeElement")
        fill(c, 1, 2, 14, 10, 185)
        c.page.set_viewport_size({"width": width, "height": 844})
        c.clock(day(25))
        c.click("open-finish")
        c.click("confirm-end")
        c.wait(lambda: c.testid("training-detail").is_visible())
        c.mark("end")
        c.testid("session-result").locator(
            '[data-id="' + second + '"]'
        ).first.scroll_into_view_if_needed()
        c.mark("end-second")
        c.proof["overflow"] = {
            name: step
            for name, step in c.proof["steps"].items()
            if any(
                d.get("width", 0) > d.get("client", 0) + 1 for d in [step["page"], step["frame"]]
            )
        }
        print(
            "COMPLETE",
            width,
            scaled,
            c.proof["before_px"],
            size(),
            list(c.proof["overflow"]),
            flush=True,
        )


if __name__ == "__main__":
    with sync_playwright() as pw:
        b = web.browser_launch(pw)
        for spec in sys.argv[2:]:
            w, scale = map(int, spec.split("-"))
            run(b, w, Path(sys.argv[1]).resolve(), scale == 150, "confirmed" in sys.argv[1])
        b.close()
