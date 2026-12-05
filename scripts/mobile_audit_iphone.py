"""Аудит на iPhone 13: переполнение, меню, кнопки, панели, темы."""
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
  const vw = window.innerWidth;
  const nav = document.querySelector('.mobile-nav');
  const navRect = nav ? nav.getBoundingClientRect() : null;
  const vv = window.visualViewport;
  const visibleBottom = vv ? vv.offsetTop + vv.height : window.innerHeight;
  const bad = [];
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
  return {
    overflow: document.documentElement.scrollWidth - vw,
    bad: bad.slice(0,5), badCount: bad.length,
    navBottom: navRect ? Math.round(navRect.bottom) : null,
    visibleBottom: Math.round(visibleBottom),
    navVisible: navRect ? navRect.bottom <= visibleBottom + 1 : false,
    innerH: window.innerHeight,
    visualH: vv ? Math.round(vv.height) : null,
  };
}
"""

problems = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    context = browser.new_context(**p.devices["iPhone 13"])
    context.grant_permissions(["notifications"], origin=BASE)
    page = context.new_page()
    page.goto(f"{BASE}/ui/login", wait_until="domcontentloaded")
    page.fill("#loginInput", "admin")
    page.fill("#passInput", "Milk-DTmVxRYA")
    page.click("button[type=submit]")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(900)
    if page.locator("#onboardingModal.show").count():
        page.locator("#onboardingModal .btn-primary").click()
        page.wait_for_timeout(400)

    for path in PAGES:
        page.goto(BASE + path, wait_until="domcontentloaded")
        page.wait_for_timeout(200)
        d = page.evaluate(JS)
        flag = ""
        if d["overflow"] > 1 or d["badCount"]:
            flag = " <--"
            problems.append((path, d["overflow"], d["bad"][:2]))
        print(f"{path:28} overflow={d['overflow']:3} вылеты={d['badCount']:2} "
              f"navBottom={d['navBottom']} visBottom={d['visibleBottom']}{flag}")

    # меню: клики
    page.goto(BASE + "/ui", wait_until="domcontentloaded")
    page.wait_for_timeout(300)
    nav_links = page.locator(".mobile-nav a")
    print("\nнижнее меню: пунктов", nav_links.count())
    for i in range(nav_links.count()):
        label = nav_links.nth(i).inner_text().strip().replace("\n", " ")
        nav_links.nth(i).click(timeout=6000)
        page.wait_for_load_state("domcontentloaded")
        print(f"  {label:14} -> {page.url.replace(BASE, '')}")
        page.goto(BASE + "/ui", wait_until="domcontentloaded")
        page.wait_for_timeout(200)

    # профиль и выход
    page.click("#userBtn")
    page.wait_for_timeout(200)
    page.screenshot(path=str(SHOTS / "mobile_final_menu.png"))
    page.locator("#userPanel").get_by_text("Выйти", exact=True).first.click()
    page.wait_for_load_state("domcontentloaded")
    print("\nвыход с телефона:", page.url)
    if "/ui/login" not in page.url:
        problems.append(("logout", page.url))

    browser.close()

print("\nПРОБЛЕМ:", problems)
