"""Финальная мобильная проверка + скриншоты ключевых страниц."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
PAGES = [
    "/ui", "/ui/receiving", "/ui/receiving/bulk", "/ui/scan", "/ui/board", "/ui/shift",
    "/ui/lab", "/ui/economics", "/ui/plan", "/ui/analytics", "/ui/metrics", "/ui/suppliers",
    "/ui/reports", "/ui/users", "/ui/backups", "/ui/profile/notifications", "/ui/requests",
    "/ui/activity", "/ui/norms", "/ui/import", "/ui/system", "/ui/batches/29",
    "/ui/labels?ids=1,2", "/ui/lab/journal", "/ui/profile/2fa",
]
SHOTS = Path(r"C:\moloko\screenshots")
SHOTS.mkdir(exist_ok=True)

JS = r"""
() => {
  const vw = window.innerWidth;
  const bad = [];
  function scrollableAncestor(el) {
    let node = el.parentElement;
    while (node && node !== document.body) {
      const st = getComputedStyle(node);
      if ((st.overflowX === 'auto' || st.overflowX === 'scroll') && node.scrollWidth > node.clientWidth + 1) {
        return node;
      }
      node = node.parentElement;
    }
    return null;
  }
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0) continue;
    if (st.position === 'fixed') continue;
    if (r.right > vw + 1 && !scrollableAncestor(el)) {
      bad.push({tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,60),
                right: Math.round(r.right)});
    }
  }
  const nav = document.querySelector('.mobile-nav');
  const main = document.querySelector('.main');
  const navH = nav ? Math.round(nav.getBoundingClientRect().height) : 0;
  const mainPad = main ? parseInt(getComputedStyle(main).paddingBottom) : 0;
  const small = [];
  for (const el of document.querySelectorAll('button, a.btn, input, select')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && (r.height < 38 || r.width < 38)) {
      small.push({tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,40),
                  w: Math.round(r.width), h: Math.round(r.height)});
    }
  }
  return {overflowX: document.documentElement.scrollWidth - vw, bad: bad.slice(0,6),
          badCount: bad.length, navH, mainPad, smallCount: small.length, small: small.slice(0,5)};
}
"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    context = browser.new_context(viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True, device_scale_factor=2)
    page = context.new_page()
    page.goto(f"{BASE}/ui/login", wait_until="domcontentloaded")
    page.fill("#loginInput", "admin")
    page.fill("#passInput", "Milk-DTmVxRYA")
    page.click("button[type=submit]")
    page.wait_for_load_state("domcontentloaded")

    lines, problems = [], 0
    for path in PAGES:
        response = page.goto(BASE + path, wait_until="domcontentloaded")
        page.wait_for_timeout(200)
        d = page.evaluate(JS)
        bad = d["overflowX"] > 1 or d["badCount"] or d["mainPad"] < d["navH"]
        if bad:
            problems += 1
        lines.append(f"{response.status} {path:26} overflow={d['overflowX']} "
                     f"вылеты={d['badCount']} nav={d['navH']}px/pad={d['mainPad']}px "
                     f"мелких={d['smallCount']}{'  <--' if bad else ''}")
        for item in d["bad"][:2]:
            lines.append(f"      {item}")
    print("\n".join(lines))
    print("\nСТРАНИЦ С ПРОБЛЕМАМИ:", problems)

    # скриншоты
    for theme, pages in [
        ("light", {"/ui": "dashboard", "/ui/receiving": "receiving", "/ui/lab": "lab", "/ui/reports": "reports"}),
        ("dark", {"/ui": "dashboard_dark", "/ui/lab": "lab_dark"}),
    ]:
        context.add_cookies([{"name": "milk_theme", "value": theme, "url": BASE}])
        for path, name in pages.items():
            page.goto(BASE + path, wait_until="domcontentloaded")
            page.wait_for_timeout(300)
            shot = SHOTS / f"mobile_{name}.png"
            page.screenshot(path=str(shot))
            print("скриншот:", shot.name)

    browser.close()
