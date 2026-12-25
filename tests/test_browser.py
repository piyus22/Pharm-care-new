"""The app in a real browser: every page, the tool from start to finish, and
what happens when something goes wrong.

    pip install -r requirements-browser.txt
    playwright install chromium firefox webkit
    pytest -m browser                          # Chrome's engine
    PHARMCARE_BROWSER=webkit pytest -m browser # Safari's engine, or firefox

Left out of a plain ``pytest`` run, so that starting the app stays quick.
Genotyping is stubbed here, apart from the one test that says it is real:
test_e2e.py covers the genetics.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="needs requirements-browser.txt")

from werkzeug.serving import make_server  # noqa: E402

from app import create_app  # noqa: E402
from app.config import Config  # noqa: E402
from app.pgx import pipeline, service, vcf  # noqa: E402
from app.pgx.catalog import get_catalog  # noqa: E402
from app.pgx.pipeline import GenotypeResult  # noqa: E402
from app.web import routes  # noqa: E402

pytestmark = pytest.mark.browser
expect = sync_api.expect

ENGINE = os.environ.get("PHARMCARE_BROWSER", "chromium")
# Safari on a Mac skips buttons on a plain Tab unless its owner says otherwise.
TAB = "Alt+Tab" if ENGINE == "webkit" and sys.platform == "darwin" else "Tab"
#: Every heading the results page can have.
RESULTS = re.compile("closer look|Usual dose|Your result")
EXAMPLE = routes.EXAMPLE_DIR / "example.vcf.gz"
PAGES = ("/", "/about", "/analyse", "/medicines", "/privacy", "/terms", "/nope")
MANY = (
    "clopidogrel", "amitriptyline", "tacrolimus", "omeprazole", "azathioprine", "celecoxib",
    "citalopram", "tramadol", "codeine", "fluorouracil", "ibuprofen", "ondansetron", "tamoxifen",
)
SCREENS = {
    "laptop": (1440, 900),
    "tablet": (820, 1180),
    "phone": (390, 844),
    "small phone": (320, 568),
    "phone on its side": (844, 390),
    "small laptop": (1280, 640),
}
REAL = (
    not pipeline.check_bundle(["CYP2C19"])
    and not vcf.check_tools()
    and shutil.which("java") is not None
)


def fake_analyse(*, drug_names, progress, **_):
    """Real reports for made-up genotypes, slow enough to be watched."""
    progress("Reading CYP2C19")
    time.sleep(fake_analyse.seconds)
    catalog = get_catalog()
    calls = {
        gene: [GenotypeResult(gene, "S1", "*1/*2", "Intermediate Metabolizer")]
        for gene in catalog.genes()
    }
    return [
        service._build_report(drug=catalog.get(d), sample="S1", per_gene=calls, failures={})
        for d in drug_names
    ]


fake_analyse.seconds = 0.2


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    app = create_app(
        Config(
            environment="test",
            work_root=tmp_path_factory.mktemp("jobs"),
            rate_limit_per_hour=0,
            max_upload_mb=1,
        )
    )
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    software = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    with sync_api.sync_playwright() as p:
        options = {
            "chromium": {"args": software},
            # Without a graphics card, Firefox needs both of these and a screen
            # to draw WebGL. CI gives it a virtual one (PHARMCARE_HEADED).
            "firefox": {
                "headless": not os.environ.get("PHARMCARE_HEADED"),
                "firefox_user_prefs": {
                    "webgl.force-enabled": True,
                    "webgl.forbid-software": False,
                }
            },
        }
        opened = getattr(p, ENGINE).launch(**options.get(ENGINE, {}))
        yield opened
        opened.close()


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(routes, "analyse", fake_analyse)
    monkeypatch.setattr(fake_analyse, "seconds", 0.2)
    return fake_analyse


@pytest.fixture()
def visit(browser, site, request):
    """Open a page, and fail the test on any script error or outside request."""
    contexts, faults = [], []

    def go(path="/", screen="laptop", picture=False, **options):
        width, height = SCREENS[screen]
        context = browser.new_context(
            viewport={"width": width, "height": height},
            has_touch=width < 900,
            base_url=site,
            **options,
        )
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda e: faults.append(f"script error: {e}"))
        page.on(
            "request",
            lambda r: None
            if r.url.startswith((site, "data:", "blob:"))
            else faults.append(f"outside request: {r.url}"),
        )
        if not picture:  # quicker, and proves the page is whole without it
            page.route("**/three.min.js*", lambda r: r.abort())
        page.goto(path)
        return page

    yield go
    for context in contexts:
        context.close()
    assert not faults


def choose(page, *names):
    for name in names:
        page.fill("#find", name)
        page.press("#find", "Enter")


def fill(page, *names):
    page.set_input_files("#file", EXAMPLE)
    choose(page, *(names or ("clopidogrel", "tamoxifen")))
    page.check("#agree")


def chosen(page):
    return page.eval_on_selector_all("#meds :checked", "all => all.map(x => x.value)")


def box(page, selector):
    return page.eval_on_selector(
        selector,
        "e => { const b = e.getBoundingClientRect(); return [b.top, b.bottom, b.left, b.right]; }",
    )


# -- every page ---------------------------------------------------------------


@pytest.mark.parametrize("screen", SCREENS)
@pytest.mark.parametrize("path", PAGES)
def test_page_fits_the_screen(visit, path, screen):
    page = visit(path, screen)
    expect(page.locator("h1")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    # Everything that can be pressed can be scrolled to by hand, and nothing lies on it.
    assert page.evaluate("getComputedStyle(document.body).overflowY") == "visible"
    hidden = page.evaluate("""() => [...document.querySelectorAll('#view a, #view button, #view input, #view select, #view summary')]
        .filter(e => !e.closest('.skip,.unseen,[hidden]') && e.offsetParent !== null || e.closest('.bar'))
        .filter(e => {
          e.scrollIntoView({block: 'center', behavior: 'instant'});
          const r = e.getClientRects()[0];
          const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          return !top || !(e.contains(top) || top.closest('label,.drop')?.contains(e));
        }).map(e => e.outerHTML.slice(0, 90))""")
    assert not hidden


@pytest.mark.parametrize("screen", ["laptop", "phone"])
@pytest.mark.parametrize("path", PAGES)
def test_page_passes_the_accessibility_check(visit, path, screen):
    axe = pytest.importorskip("axe_playwright_python.sync_playwright")
    page = visit(path, screen, reduced_motion="reduce")
    found = axe.Axe().run(page).response["violations"]
    assert not [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in found]


def test_links_move_between_pages_without_a_reload(visit):
    page = visit("/")
    page.evaluate("window.same = true")
    page.click("text=Open the tool")
    expect(page.locator("h1")).to_have_text("Check your medicines")
    page.click(".bar >> text=What is it?")
    expect(page).to_have_url(re.compile("/about$"))
    expect(page.locator("h1")).to_be_focused()
    page.go_back()
    expect(page.locator("h1")).to_have_text("Check your medicines")
    page.go_forward()
    expect(page.locator("h1")).to_have_text("What is PharmCare?")
    page.click(".mark")
    expect(page.locator("h1")).to_have_text("PharmCare")
    assert page.evaluate("window.same") is True


# -- the picture --------------------------------------------------------------


@pytest.mark.parametrize("screen", ["laptop", "phone"])
def test_pressing_a_pill_names_a_medicine(visit, screen):
    page = visit("/", screen, picture=True)
    page.wait_for_function("!!window.PCPack")
    seen = set()
    width, height = SCREENS[screen]
    spots = (
        [(0.55, 0.42), (0.65, 0.42), (0.76, 0.42), (0.85, 0.42)]
        if screen == "laptop"
        else [(0.2, 0.29), (0.4, 0.29), (0.6, 0.29), (0.8, 0.29)]
    )
    page.wait_for_timeout(600)
    for x, y in spots:
        page.mouse.click(width * x, height * y, delay=40)
        page.wait_for_timeout(120)
        if page.locator("#tell h2").count():
            seen.add(page.locator("#tell h2").inner_text())
    assert len(seen) >= 3


@pytest.mark.parametrize("screen", SCREENS)
def test_home_fits_one_screen_with_nothing_overlapping(visit, screen):
    page = visit("/", screen, reduced_motion="reduce")
    page.eval_on_selector("[data-pill]", "pill => pill.click()")
    # The longest name and use there are.
    page.evaluate("""() => { const uses = [...document.querySelectorAll('#uses li')];
        const long = uses.sort((a, b) => b.textContent.length - a.textContent.length)[0];
        document.querySelector('#tell h2').textContent = long.dataset.name;
        document.querySelector('#tell p').textContent = long.textContent; }""")
    assert page.evaluate("document.documentElement.scrollHeight - innerHeight") <= 0
    _, bottom, left, _ = box(page, "#tell .fall")
    htop, hbottom, _, hright = box(page, ".hero")
    assert bottom <= SCREENS[screen][1] and hbottom <= SCREENS[screen][1]
    assert bottom <= htop + 1 or left >= hright - 1


def test_page_is_whole_without_the_picture(visit):
    page = visit("/")
    expect(page.locator("body.no-picture")).to_be_visible()
    page.click("text=Open the tool")
    expect(page.locator("#go")).to_be_visible()


@pytest.mark.parametrize("screen", ["laptop", "small laptop", "tablet", "phone", "small phone"])
@pytest.mark.parametrize("path", ["/", "/analyse"])
def test_the_pack_never_lies_over_the_words(visit, path, screen):
    """The pack is drawn inside its box, and nothing else is, at any scroll."""
    page = visit(path, screen, picture=True, reduced_motion="reduce")
    page.wait_for_function("!!window.PCPack")
    if path == "/analyse":
        choose(page, *MANY)
    script = """() => {
        const box = document.querySelector('[data-box]').getBoundingClientRect();
        const c = document.getElementById('pack');
        const small = Object.assign(document.createElement('canvas'), { width: innerWidth, height: innerHeight });
        const g = small.getContext('2d', { willReadFrequently: true });
        g.drawImage(c, 0, 0, innerWidth, innerHeight);
        const d = g.getImageData(0, 0, innerWidth, innerHeight).data;
        let top = 1e9, bottom = -1;
        for (let y = 0; y < innerHeight; y++) for (let x = 0; x < innerWidth; x += 3) {
          const k = (y * innerWidth + x) * 4;
          if (d[k + 3] > 60 && d[k] + d[k + 1] + d[k + 2] < 640) { top = Math.min(top, y); bottom = Math.max(bottom, y); }
        }
        const words = [...document.querySelectorAll('.dis, .under, .ok, .go, #tell, .hero')]
          .map((e) => e.getBoundingClientRect())
          .filter((r) => r.width && r.left < box.right && r.right > box.left && r.top < box.bottom - 1 && r.bottom > box.top + 1);
        return { box: [box.top, box.bottom], drawn: [top, bottom], words: words.length };
    }"""
    for where in (0, 0.5, 1):
        page.evaluate("k => scrollTo(0, (document.documentElement.scrollHeight - innerHeight) * k)", where)
        page.wait_for_timeout(350)
        # Drawn and read in the same frame: WebGL clears its picture afterwards.
        seen = page.evaluate(
            "() => new Promise(r => { dispatchEvent(new Event('scroll')); r((" + script + ")()); })"
        )
        assert not seen["words"], (where, seen)
        if seen["drawn"][1] >= 0:
            assert seen["drawn"][1] <= seen["box"][1] + 10, (where, seen)


# -- the tool -----------------------------------------------------------------


def test_a_run_from_start_to_finish(visit, fake):
    page = visit("/analyse")
    fill(page, "Plavix", "tamoxifen")
    expect(page.locator("#med-line")).to_have_text("2 medicines chosen")
    page.click("#go")
    expect(page.locator("#go")).to_contain_text("Reading your genes")
    expect(page.locator("h1")).to_have_text(RESULTS)
    expect(page.locator(".res > li")).to_have_count(2)
    expect(page.locator(".res")).to_contain_text("medicines to avoid")
    page.click("text=Change my choices")
    assert chosen(page) == ["clopidogrel", "tamoxifen"]


def test_a_thirteenth_medicine_opens_a_second_strip(visit, fake):
    page = visit("/analyse", picture=True)
    fill(page, *MANY[:12])
    expect(page.locator("#strips")).to_be_hidden()
    choose(page, MANY[12])
    expect(page.locator("#strips [aria-pressed=true]")).to_have_text("Strip 2")
    page.click("text=Strip 1")
    expect(page.locator("#strips [aria-pressed=true]")).to_have_text("Strip 1")
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)
    expect(page.locator(".res > li")).to_have_count(13)
    page.click("text=Change my choices")
    page.locator("#meds .key", has_text=MANY[12]).click()
    expect(page.locator("#strips")).to_be_hidden()


def test_two_full_strips_take_no_more(visit):
    page = visit("/analyse")
    page.click("#all")
    keys = page.locator("#meds .key")
    for i in range(25):
        keys.nth(i).click()
    assert len(chosen(page)) == 24
    expect(page.locator("#med-line")).to_contain_text("The strips hold 24")


def test_the_wheel_scrolls_smoothly_and_arrives(visit, fake):
    page = visit("/analyse")
    fill(page, *MANY)
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)
    page.wait_for_function("!!window.Lenis")
    page.mouse.move(600, 500)
    page.mouse.wheel(0, 400)
    seen = []
    for _ in range(60):
        page.wait_for_timeout(25)
        seen.append(page.evaluate("scrollY"))
    assert len({round(y) for y in seen}) > 4, seen
    assert abs(seen[-1] - 400) < 3, seen


def test_missing_answers_are_pointed_out_one_at_a_time(visit):
    page = visit("/analyse")
    page.click("#go")
    expect(page.locator("#file-line")).to_contain_text("Choose a file")
    expect(page.locator("#file")).to_be_focused()
    page.set_input_files("#file", EXAMPLE)
    page.click("#go")
    expect(page.locator("#find")).to_be_focused()
    choose(page, "codeine")
    page.click("#go")
    expect(page.locator("#agree")).to_be_focused()


@pytest.mark.parametrize(
    ("name", "body", "says"),
    [
        ("me.pdf", b"x", "not a VCF"),
        ("me.vcf", b"", "empty"),
        ("me.vcf", b"x" * 1_100_000, "limit is 1 MB"),
    ],
)
def test_wrong_files_are_refused_before_they_are_sent(visit, name, body, says):
    page = visit("/analyse")
    page.set_input_files("#file", {"name": name, "mimeType": "text/plain", "buffer": body})
    expect(page.locator("#file-line")).to_contain_text(says)


def test_choices_survive_the_tool_link(visit):
    """Pressing "Tool" while on the tool must not empty the form."""
    page = visit("/analyse")
    fill(page)
    page.click(".bar >> text=Tool")
    page.wait_for_timeout(500)
    assert chosen(page) == ["clopidogrel", "tamoxifen"]
    expect(page.locator("#file-name")).to_have_text(EXAMPLE.name)


def test_choices_survive_other_pages_and_back(visit):
    page = visit("/analyse")
    fill(page)
    page.click("footer >> text=Privacy")
    expect(page.locator("h1")).not_to_have_text("Check your medicines")
    page.click(".bar >> text=What is it?")
    expect(page.locator("h1")).to_have_text("What is PharmCare?")
    page.click(".bar >> text=Tool")
    assert chosen(page) == ["clopidogrel", "tamoxifen"]


def test_a_result_that_arrives_elsewhere_is_waiting_on_the_tool_page(visit, fake):
    page = visit("/analyse")
    fill(page)
    page.click("#go")
    page.click(".bar >> text=What is it?")
    page.wait_for_timeout(1800)
    expect(page.locator("h1")).to_have_text("What is PharmCare?")
    page.click(".bar >> text=Tool")
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_the_browser_back_button_from_the_results(visit, fake):
    page = visit("/analyse")
    fill(page)
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)
    page.go_back()
    expect(page.locator("h1")).to_have_text("Check your medicines")
    assert chosen(page) == ["clopidogrel", "tamoxifen"]
    page.go_forward()
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_a_double_press_sends_one_check(visit, fake):
    page = visit("/analyse")
    fill(page)
    sent = []
    page.on("request", lambda r: sent.append(r) if r.url.endswith("/submit") else None)
    page.dblclick("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)
    assert len(sent) == 1


def test_an_example_run_never_sends_a_chosen_file(visit, fake):
    page = visit("/analyse")
    fill(page)
    page.check("[name=source][value=example]")
    with page.expect_request("**/submit") as sent:
        page.click("#go")
    assert b'name="file"' not in (sent.value.post_data_buffer or b"")
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_the_whole_form_works_from_the_keyboard(visit, fake):
    page = visit("/analyse")
    for _ in range(40):
        page.keyboard.press(TAB)
        if page.evaluate("document.activeElement.name") == "source":
            break
    page.keyboard.press("ArrowRight")
    page.focus("#find")
    page.keyboard.type("codeine")
    page.keyboard.press("Enter")
    page.focus("#agree")
    page.keyboard.press("Space")
    page.keyboard.press(TAB)
    expect(page.locator("#go")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_without_scripts_the_form_still_works(visit, fake):
    page = visit("/analyse", java_script_enabled=False)
    page.wait_for_timeout(900)  # Playwright cannot tell that the entrance has ended
    page.set_input_files("#file", EXAMPLE)
    page.locator("#meds .key", has_text="clopidogrel").click()
    page.locator(".ok").click()
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS, timeout=15000)


# -- when things go wrong -----------------------------------------------------


@pytest.mark.parametrize(
    ("url", "answer", "says"),
    [
        ("**/submit", None, "could not be reached"),
        ("**/submit", (503, '{"error": "The server is busy."}'), "The server is busy."),
        ("**/submit", (502, "<html>bad gateway</html>"), "Something went wrong"),
        ("**/status", (404, "{}"), "expired"),
        ("**/status", (200, '{"state": "error", "error": "No such gene."}'), "No such gene."),
    ],
)
def test_a_failed_check_says_why_and_can_be_retried(visit, fake, url, answer, says):
    page = visit("/analyse")
    fill(page)
    page.route(
        url,
        lambda r: r.fulfill(status=answer[0], body=answer[1]) if answer else r.abort(),
    )
    page.click("#go")
    expect(page.locator("#go-line")).to_contain_text(says)
    page.unroute(url)
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_a_brief_loss_of_connection_is_survived(visit, fake):
    page = visit("/analyse")
    fill(page)
    left = [2]

    def flaky(route):
        left[0] -= 1
        route.abort() if left[0] >= 0 else route.continue_()

    page.route("**/status", flaky)
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS)


def test_an_expired_result_says_so(visit):
    page = visit("/jobs/deadbeef")
    expect(page.locator("main")).to_contain_text("expired")
    page.click("text=Open the tool")
    expect(page.locator("#go")).to_be_visible()


@pytest.mark.skipif(not REAL, reason="needs the reference bundle, htslib and Java")
@pytest.mark.parametrize("screen", ["laptop", "phone"])
def test_a_real_check_of_a_real_file(visit, screen):
    page = visit("/analyse", screen, picture=True)
    fill(page, "clopidogrel", "tamoxifen")
    page.click("#go")
    expect(page.locator("h1")).to_have_text(RESULTS, timeout=60000)
    expect(page.locator(".res > li").first).to_contain_text("Avoid standard dose")
