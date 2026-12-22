import os
from pathlib import Path

from playwright.sync_api import sync_playwright


screenshots = Path(os.environ.get("SHOTS", "screenshots"))
screenshots.mkdir(parents=True, exist_ok=True)
url = os.environ.get("DEALSCOPE_URL", "http://127.0.0.1:5173/")
browser_path = os.environ.get("CHROMIUM_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=browser_path, headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.set_default_timeout(10000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://www.cheapshark.com/**", lambda route: route.abort())
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector(".card")

    assert page.locator(".card").count() == 4
    assert page.locator(".card .feature-label").count() == 4
    assert page.locator(".card").evaluate_all(
        "cards => new Set(cards.map(card => card.getAttribute('href'))).size"
    ) == 4
    assert "USD" in page.locator("body").inner_text()
    assert "2026-12-21" in page.locator("body").inner_text()
    assert "好评" in page.locator(".card").first.inner_text()
    assert page.locator(".ranking .tabs button").count() == 4

    tabs = page.locator(".ranking .tabs button")
    for index in range(tabs.count()):
        tabs.nth(index).click()
        page.wait_for_function(
            "document.querySelectorAll('.ranking .line[role=link]').length > 0"
        )
        count = page.locator(".ranking .line[role=link]").count()
        assert 0 < count <= 10
        if index == 1:
            assert count == 5
        if index == 2:
            assert page.locator(".price-filters button").count() == 3
            page.locator(".price-filters button").first.click()
            prices = page.locator(".ranking .line[role=link] b").all_text_contents()
            assert all(float(price.replace("$", "")) <= 1 for price in prices)

    tabs.first.click()
    tooltip_button = page.locator(".help-trigger")
    tooltip_button.hover()
    assert page.locator(".score-help").evaluate(
        "element => getComputedStyle(element).visibility"
    ) == "visible"
    tooltip_button.click()
    assert "open" in page.locator(".score-help").get_attribute("class")

    page.locator(".ranking .pages button").nth(1).click()
    page.wait_for_function(
        "document.querySelector('.ranking .line[role=link] .rank')?.textContent.trim() === '11'"
    )

    game_name = page.locator(".card strong").first.inner_text().strip()
    search = page.locator("input[type='search']").first
    search.fill(game_name)
    search.press("Enter")
    page.wait_for_selector(".choice")
    page.locator(".choice").first.click()
    page.wait_for_selector(".detailTop")
    page.wait_for_selector(".hint")
    detail = page.locator("body").inner_text()
    for label in ["距历史最低价", "本站记录最低价", "推荐指数", "历史价格走势"]:
        assert label in detail
    assert "显示截至 2026-12-21" in detail
    assert page.locator(".historical").count() == 1

    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not errors, errors

    if os.environ.get("SHOTS"):
        page.screenshot(path=str(screenshots / "dealscope-mobile.png"), full_page=True)
    print("PASS: production feeds, ranking tabs/paging, tooltip, search, detail fallback/history, mobile width")
    browser.close()
