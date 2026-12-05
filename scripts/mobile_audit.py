"""Полный мобильный аудит: переполнение, размер кнопок, меню, панели, темы."""
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
SHOTS = Path(r"C:\moloko\screenshots")
PAGES = [
    "/ui", "/ui/receiving", "/ui/receiving/bulk", "/ui/scan", "/ui/board", "/ui/shift",
    "/ui/lab", "/ui/lab/journal", "/ui/economics", "/ui/plan", "/ui/analytics", "/ui/metrics",
    "/ui/suppliers", "/ui/production", "/ui/traceability", "/ui/reports", "/ui/integrations",
    "/ui/norms", "/ui/users", "/ui/audit", "/ui/activity", "/ui/backups", "/ui/system",
    "/ui/sessions", "/ui/requests", "/ui/import", "/ui/profile", "/ui/profile/2fa",
    "/ui/profile/notifications",
]

JS = r"""
() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const bad = [];
  const small = [];
  function scrollable(el) {
    let n = el.parentElement;
    while (n && n !== document.body) {
      const st = getComputedStyle(n);
      if ((st.overflowX === 'auto' || st.overflowX === 'scroll') && n.scrollWidth > n.clientWidth + 1) return n;
      n = n.parentElement;
    }
    return null;
  }
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || st.position === 'fixed') continue;
    if (r.right > vw + 1 && !scrollable(el)) {
      bad.push({tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,50), right: Math.round(r.right)});
    }
  }
  for (const el of document.querySelectorAll('button, a.btn, input, select, .nav-item, .mobile-nav a')) {
    const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (r.height < 34 || r.width < 30) {
      small.push({tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,40),
                  w: Math.round(r.width), h: Math.round(r.height)});
    }
  }
  return {overflow: document.documentElement.scrollWidth - vw, bad: bad.slice(0,5), badCount: bad.length,
          small: small.slice(0,6), smallCount: small.length,
          topbar: document.querySelector('.topbar') ? Math.round(document.querySelector('.topbar').getBoundingClientRect().height) : 0,
          hasMobileNav: !!document.querySelector('.mobile-nav')};
}
"""

problems = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    context = browser.new_context(viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True, device_scale_factor=2)
    context.grant_permissions(["notifications"], origin=BASE)
    page = context.new_page()
    page.goto(f"{BASE}/ui/login", wait_until="domcontentloaded")
    page.fill("#loginInput", "admin")
    page.fill("#passInput", "Milk-DTmVxRYA")
    page.click("button[type=submit]")
    page.wait_for_load_state("domcontentloaded")

    total_bad = total_small = 0
    for path in PAGES:
        page.goto(BASE + path, wait_until="domcontentloaded")
        page.wait_for_timeout(150)
        d = page.evaluate(JS)
        total_bad += d["badCount"]
        total_small += d["smallCount"]
        if d["overflow"] > 1 or d["badCount"]:
            problems.append((path, "overflow", d["overflow"], d["bad"][:2]))
        print(f"{path:28} overflow={d['overflow']} вылеты={d['badCount']} мелких={d['smallCount']}")

    print("\nвсего вылетов:", total_bad, "| мелких элементов (<34px):", total_small)

    # нижнее меню: переходы
    page.goto(BASE + "/ui", wait_until="domcontentloaded")
    items = page.locator(".mobile-nav a")
    print("пунктов нижнего меню:", items.count())
    for i in range(items.count()):
        label = items.nth(i).inner_text().strip()
        items.nth(i).click()
        page.wait_for_load_state("domcontentloaded")
        print(f"  {label:14} -> {page.url.replace(BASE, '')}")
        page.goto(BASE + "/ui", wait_until="domcontentloaded")

    # панели
    page.click("#userBtn")
    assert page.locator("#userPanel").is_visible()
    page.screenshot(path=str(SHOTS / "mobile_audit_menu.png"))
    page.click("body", position={"x": 200, "y": 600})
    page.click("#notifBtn")
    assert page.locator("#notifPanel").is_visible()
    page.keyboard.press("Escape")

    # темы на телефоне
    for theme in ("light", "dark", "hacker"):
        page.goto(BASE + "/ui", wait_until="domcontentloaded")
        page.click(f'#themeSwitch button[data-theme-value="{theme}"]')
        page.wait_for_timeout(200)
        d = page.evaluate(JS)
        attr = page.evaluate("document.documentElement.getAttribute('data-theme')")
        print(f"тема {theme:6}: attr={attr} overflow={d['overflow']}")
        if attr != theme or d["overflow"] > 1:
            problems.append((theme, "theme"))

    page.screenshot(path=str(SHOTS / "mobile_audit_home.png"))
    browser.close()

print("\nПРОБЛЕМ:", problems)
