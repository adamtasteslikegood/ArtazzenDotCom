"""Run the actual Find prototype in Chromium with every network request intercepted."""

import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, Error, Page, Route, expect, sync_playwright

ORIGIN = "http://127.0.0.1:8743"
ALTERNATE = "http://localhost:8743"
FIND = Path(__file__).resolve().parents[1] / "docs" / "prototypes" / "find"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch()
        except Error as exc:
            if os.environ.get("CI") or "Executable doesn't exist" not in str(exc):
                raise
            pytest.skip("Run python -m playwright install chromium")
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    def serve(route: Route) -> None:
        url = urlsplit(route.request.url)
        if f"{url.scheme}://{url.netloc}" in (ORIGIN, ALTERNATE):
            if url.path == "/picks":
                return route.fulfill(json=[])
            if url.path in ("/", "/index.html", "/find.js", "/find.css", "/blooms.png"):
                return route.fulfill(path=FIND / (url.path[1:] or "index.html"))
        route.abort()

    context = browser.new_context(
        base_url=ORIGIN, offline=True, service_workers="block"
    )
    context.route("**/*", serve)
    yield context.new_page()
    context.close()


def submit(page: Page, text: str) -> None:
    query = page.locator("#query")
    query.fill(text)
    query.press("Enter")


def test_search_announces_results_and_no_matches(page: Page) -> None:
    item = {"key": "/artwork/test.jpg", "metadata": {"title": "Test work"}}
    page.route("/search", lambda route: route.fulfill(json={"result": {"chunks": []}}))
    page.route(
        "/search",
        lambda route: route.fulfill(json={"result": {"chunks": [{"item": item}]}}),
        times=1,
    )
    page.goto("/")
    page.locator("#suggestions button").first.click()
    status = page.get_by_role("status")
    expect(status).to_have_text("1 artwork found.")
    expect(page.locator("#query")).to_be_focused()
    expect(page.locator("#results .caption")).to_have_text("Test work")
    submit(page, "none")
    expect(status).to_have_text("No matches.")
    expect(page.locator("#results .work")).to_have_count(0)


def test_chat_announcement_history_and_reset(page: Page) -> None:
    messages = []

    def answer(route: Route) -> None:
        messages.append(route.request.post_data_json["messages"])
        route.fulfill(json={"choices": [{"message": {"content": "A lotus."}}]})

    page.route("/chat/completions", answer)
    page.goto("/")
    page.locator("#chat-mode").click()
    submit(page, "What flower?")
    expect(page.get_by_role("status")).to_contain_text("Answer ready.")
    expect(page.locator(".answer")).to_have_text("A lotus.")
    submit(page, "What color?")
    expect(page.locator(".answer")).to_have_count(2)
    assert messages[1] == [
        {"role": "user", "content": "What flower?"},
        {"role": "assistant", "content": "A lotus."},
        {"role": "user", "content": "What color?"},
    ]
    page.locator("#new-chat").click()
    submit(page, "Start over")
    expect(page.locator(".answer")).to_have_count(1)
    assert messages[-1] == [{"role": "user", "content": "Start over"}]


@pytest.mark.parametrize("action", ["stop", "switch"])
def test_repeat_submit_and_late_response(page: Page, action: str) -> None:
    # Hold JSON parsing after the response arrives. A transport abort alone
    # cannot prevent an already queued result from replacing the next view.
    page.add_init_script("""const parse = Response.prototype.json;
        Response.prototype.json = async function () {
          const data = await parse.call(this);
          if (this.url.endsWith('/search')) {
            await new Promise(resolve => { window.releaseSearch = resolve; });
          }
          return data;
        };""")
    requests = []

    def search(route: Route) -> None:
        requests.append(route.request)
        route.fulfill(json={"result": {"chunks": []}})

    page.route("/search", search)
    page.goto("/")
    submit(page, "Blue")
    page.wait_for_function("typeof window.releaseSearch === 'function'")
    page.locator("#composer").evaluate("form => form.requestSubmit()")
    stop = page.get_by_role("button", name="Stop", exact=True)
    expect(stop).to_be_visible()
    if action == "stop":
        stop.press("Enter")
        expect(page.locator("#query")).to_be_focused()
    else:
        page.locator("#chat-mode").click()
        expect(page.locator("#query")).to_have_value("")
    page.evaluate("window.releaseSearch()")
    expect(page.locator("#results")).to_be_hidden()
    expect(page.get_by_role("status")).to_have_text(
        "Search stopped." if action == "stop" else ""
    )
    assert len(requests) == 1


@pytest.mark.parametrize(
    "theme,error", [("light", "rgb(165, 40, 16)"), ("dark", "rgb(255, 152, 114)")]
)
def test_chat_rate_limit_border_after_blur(page: Page, theme: str, error: str) -> None:
    page.emulate_media(color_scheme=theme)
    page.route("/chat/completions", lambda route: route.fulfill(status=429))
    page.route("/search", lambda route: route.fulfill(json={"result": {"chunks": []}}))
    page.goto("/")
    page.locator("#chat-mode").click()
    submit(page, "Flowers")
    status = page.get_by_role("status")
    expect(status).to_contain_text("Too many requests")
    page.locator("#query").blur()
    form = page.locator("#composer")
    expect(form).to_have_css("border-top-color", error)
    page.locator("#search-mode").click()
    submit(page, "Flowers")
    expect(status).to_have_text("No matches.")
    page.locator("#query").blur()
    expect(form).not_to_have_css("border-top-color", error)


def test_alternate_origin_points_to_loopback(page: Page) -> None:
    page.goto(ALTERNATE + "/")
    submit(page, "Flowers")
    expect(page.locator("#status a")).to_have_attribute("href", ORIGIN + "/")


def test_missing_script_leaves_disabled_controls_and_gallery_link(page: Page) -> None:
    page.route("/find.js", lambda route: route.abort())
    page.goto("/")
    expect(page.locator("#query")).to_be_disabled()
    expect(page.locator("#query")).not_to_have_attribute("name", "query")
    expect(page.locator("#send")).to_be_disabled()
    expect(page.locator("#preview-fallback a")).to_be_visible()


def test_shuffle_drops_old_picks_and_failed_thumbnails(page: Page) -> None:
    good = {
        "title": "Blue study",
        "href": "https://artazzen.com/artwork/blue.jpg",
        "image": "https://artazzen.com/images/blue.webp",
    }
    failed = {
        "title": "Missing work",
        "href": "https://artazzen.com/artwork/missing.jpg",
        "image": "https://artazzen.com/images/missing.webp",
    }
    page.route(good["image"], lambda route: route.fulfill(path=FIND / "blooms.png"))
    page.route(failed["image"], lambda route: route.fulfill(status=404))
    page.route("/picks", lambda route: route.fulfill(status=502))
    page.route("/picks", lambda route: route.fulfill(json=[good, failed]), times=1)
    page.goto("/")
    grid = page.locator("#picks .works")
    expect(grid).to_contain_text("Artwork unavailable")
    expect(grid).not_to_contain_text(failed["title"])
    expect(grid.get_by_role("link")).to_have_attribute("href", good["href"])
    page.locator("#shuffle").click()
    expect(grid).to_contain_text("No picks available")
    expect(grid.get_by_role("link")).to_have_count(0)
    expect(grid).not_to_contain_text(good["title"])
    expect(page.locator("#shuffle")).to_be_enabled()
    expect(page.locator("#query")).to_be_enabled()


def test_shuffle_keeps_focus_and_ignores_repeat_activation(page: Page) -> None:
    page.goto("/")
    expect(page.locator("#picks .works")).to_contain_text("No picks available")
    shuffle = page.locator("#shuffle")
    requests = []
    page.route("/picks", lambda route: requests.append(route))
    with page.expect_request("/picks"):
        shuffle.press("Enter")
    expect(shuffle).to_be_focused(timeout=1000)
    expect(shuffle).to_have_attribute("aria-disabled", "true")
    page.keyboard.press("Enter")
    requests[0].fulfill(json=[])
    expect(shuffle).to_be_enabled()
    expect(shuffle).to_be_focused()
    assert len(requests) == 1


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_masthead_keeps_controls_clear_with_a_scrollbar(page: Page, theme: str) -> None:
    page.emulate_media(color_scheme=theme)
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto("/")
    page.add_style_tag(
        content="html{scrollbar-gutter:stable} ::-webkit-scrollbar{width:15px}"
    )
    brand = page.locator(".brand").bounding_box()
    gallery = page.locator(".tools a").bounding_box()
    expect(page.locator(".brand")).to_have_css("column-gap", "4px")
    assert gallery["x"] - (brand["x"] + brand["width"]) >= 8
    assert page.locator(".masthead a, .masthead button").evaluate_all(
        "items => items.every(el => el.offsetWidth >= 44 && el.offsetHeight >= 44)"
    )
    assert page.locator("#theme").evaluate(
        "el => el.getBoundingClientRect().right <= document.body.clientWidth"
    )
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(".brand")).to_have_css("font-size", "27px")


@pytest.mark.parametrize("width", [901, 1440, 1600, 1920])
def test_desktop_chat_keeps_composer_in_place(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto("/")
    form = page.locator("#composer")
    top = form.bounding_box()["y"]
    page.locator("#chat-mode").click()
    expect(page.locator("#title")).to_have_text("Ask Artazzen.")
    assert page.locator("#title").evaluate(
        """el => el.scrollWidth <= el.clientWidth &&
            el.offsetHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight))"""
    )
    assert form.bounding_box()["y"] == pytest.approx(top, abs=1)
