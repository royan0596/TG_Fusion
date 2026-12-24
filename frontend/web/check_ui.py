"""Smoke-test only the bundled, standalone demo in a disposable Chromium profile."""
from datetime import datetime, timedelta
from pathlib import Path
import sys

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ModuleNotFoundError:
    raise SystemExit("请先安装 Python Playwright：python -m pip install playwright") from None


DEMO = (Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else
        Path(__file__).resolve().parent / "demo-dist" / "StarCore.html")
SCREENS = [(360, 800), (390, 844), (768, 1024), (1440, 900)]
KINDS = ["monitor", "group", "direct", "assistant", "join", "invite"]


def check_width(page, where):
    viewport, content = page.evaluate("""() => [
        document.documentElement.clientWidth,
        Math.max(document.documentElement.scrollWidth, document.body.scrollWidth)
    ]""")
    assert content <= viewport + 1, f"{where}: content {content}px > viewport {viewport}px"


def navigate(page, name):
    button = page.locator(f'button[data-page="{name}"]:visible').first
    expect(button).to_be_visible()
    if button.get_attribute("aria-current") != "page":
        button.click()
    expect(button).to_have_attribute("aria-current", "page")
    check_width(page, name)


def check_layouts(page):
    gallery = DEMO.as_uri() + "?look=all"
    page.goto(gallery)
    expect(page.locator("iframe")).to_have_count(6)
    page.locator("[data-favorite=C]").click()
    page.locator(".shortlist").click()
    expect(page.locator(".design-grid a")).to_have_count(1)
    page.locator("[data-look=C]").click()
    expect(page.locator(".inbox-home-item")).to_have_count(3)
    page.locator(".design-toggle").click()
    page.locator("[data-paint=A]").click()
    expect(page.locator("html")).to_have_attribute("data-tone", "A")
    expect(page.locator(".inbox-home-item")).to_have_count(3)
    for key, selector in zip("ABCDEF", [".forest", ".agenda-layout", ".inbox-home-layout",
                                        ".console-home", ".folio", ".board"]):
        page.locator(".design-toggle").click()
        page.locator(f"[data-preset={key}]").click()
        expect(page.locator(selector)).to_be_visible()
        expect(page.locator("html")).to_have_attribute("data-tone", key)
        for width, height in SCREENS:
            page.set_viewport_size({"width": width, "height": height})
            check_width(page, key)
    print("Six layouts, gallery shortlist and custom color OK")


def create_draft(page, kind):
    navigate(page, "home")
    page.locator(f'button[data-kind="{kind}"]:visible').first.click()
    form = page.locator("form.wizard")
    submit = form.locator('button[type="submit"]')
    title = "界面测试-" + kind
    form.locator("#wizard-name").fill(title)
    if kind == "group":
        form.get_by_label("添加清单").select_option(index=1)
        form.get_by_label("插入模板").select_option(index=1)
    else:
        form.locator("#wizard-targets").fill("示例甲\n示例乙\n示例甲")
        expect(form.get_by_role("status")).to_contain_text("去重后 2 个目标")
        if kind == "invite":
            form.locator("#wizard-destination").fill("示例社群")
        else:
            form.locator("#wizard-content").fill("测试草稿，不实际执行。")
    if kind == "monitor":
        submit.click()
        expect(form.get_by_role("alert")).to_contain_text("授权")
    form.locator("#wizard-consent").check()
    check_width(page, kind + ": content")
    submit.click()
    expect(form.locator(".wizard-radio")).to_be_visible()
    if kind in ("monitor", "assistant"):
        form.locator("#wizard-duration").fill("6")
    if kind == "assistant":
        form.locator("#wizard-budget").fill("12")
        form.get_by_label("定时开始").check()
        future = datetime.now() + timedelta(days=2)
        form.locator("#wizard-date").fill(future.strftime("%Y-%m-%dT%H:%M"))
    check_width(page, kind + ": schedule")
    submit.click()
    expect(form.locator(".wizard-summary")).to_be_visible()
    if kind in ("monitor", "assistant"):
        expect(form.locator(".wizard-amount")).to_contain_text("12 群·小时")
    check_width(page, kind + ": review")
    submit.click()
    expect(page.locator("button[data-task]:visible").filter(has_text=title).first).to_be_visible()
    print("Saved:", kind)


def run(browser):
    context = browser.new_context(locale="zh-CN", offline=True, service_workers="block")
    page = context.new_page()
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith(("http:", "https:")) else None)
    check_layouts(page)
    page.goto(DEMO.as_uri())
    for width, height in SCREENS:
        page.set_viewport_size({"width": width, "height": height})
        for name in ("home", "tasks", "assets", "inbox", "billing"):
            navigate(page, name)
        print(f"Navigation OK: {width}x{height}")
    navigate(page, "home")
    page.locator(".phone-switch").click()
    for width in (360, 390, 430, 768):
        page.locator(".phone-review select").select_option(str(width))
        frame = page.frame_locator(".phone-review iframe")
        expect(frame.locator("[data-kind=monitor]")).to_be_visible()
        assert page.frames[-1].evaluate("document.documentElement.scrollWidth") == width
    with page.expect_navigation(wait_until="load"):
        page.locator(".phone-review .icon-button").click()
    print("Interactive phone preview OK")
    page.set_viewport_size({"width": 360, "height": 800})
    for kind in KINDS:
        create_draft(page, kind)
    page.reload()
    navigate(page, "tasks")
    page.locator("button[data-filter=draft]:visible").first.click()
    drafts = page.locator("button[data-task]:visible")
    expect(drafts).to_have_count(len(KINDS))
    for kind in KINDS:
        expect(drafts.filter(has_text="界面测试-" + kind)).to_be_visible()
    check_width(page, "persisted drafts")
    drafts.filter(has_text="界面测试-assistant").click()
    page.get_by_role("button", name="编辑", exact=True).click()
    expect(page.locator("#wizard-targets")).to_have_value("示例甲\n示例乙")
    page.get_by_role("button", name="下一步").click()
    expect(page.locator("#wizard-budget")).to_have_value("12")
    page.go_back()
    expect(page.locator("#wizard-name")).to_have_value("界面测试-assistant")
    page.get_by_role("button", name="关闭").click()
    expect(page.locator(".wizard")).to_have_count(0)
    print("Edit and browser Back OK")
    page.evaluate("localStorage.setItem('tg-fusion.language', 'en-US')")
    page.reload()
    navigate(page, "home")
    expect(page.locator("button[data-kind=monitor]:visible").first).to_contain_text("Monitor")
    assert not errors, errors
    context.close()
    print("OK: six drafts, filters, persistence, English, no page errors or network requests")


if __name__ == "__main__":
    if not DEMO.is_file():
        raise SystemExit("未找到 web/demo-dist/StarCore.html。请先生成独立演示版。")
    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch(headless=True)
        except Error as exc:
            raise SystemExit(f"Chromium 启动失败，请检查安装：python -m playwright install chromium\n{exc}") from exc
        try:
            run(chromium)
        finally:
            chromium.close()
