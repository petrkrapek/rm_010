import re
from pathlib import Path

from conftest import ADMIN_PASSWORD, DEPUTY_PASSWORD, MAIN_PASSWORD, login, post

from app.overview import build_overview
from app.services import activate_double_control, create_version, get_family, list_scope_states
from app.wording import INVALID_INPUT, counted, error_text, file_size

APP = Path(__file__).parents[1] / "app"
CSS = (APP / "static" / "app.css").read_text(encoding="utf-8")
ROOT = re.search(r":root \{(.*?)\n\}", CSS, re.DOTALL).group(1)
TOKENS = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", ROOT))
HELPDESK = "https://helpdesk.example.test/HD-1"


def contrast(first: str, second: str) -> float:
    def luminance(value: str) -> float:
        channels = [int(value[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def overview(db, version_id):
    main, family = get_family(db, version_id)
    return build_overview(main, [{"version": item, "states": list_scope_states(db, item["id"])} for item in family])


def test_colors_and_font_sizes_come_from_tokens():
    rules = CSS.replace(ROOT, "")
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b(?![^{]*\{)|rgb\(", rules)
    literal_sizes = re.findall(r"^(?!\.lot-).*font-size: (?!var\().*$", rules, re.MULTILINE)
    assert literal_sizes == []
    used = set(re.findall(r"var\(--([\w-]+)", CSS))
    defined = set(re.findall(r"--([\w-]+):", CSS))
    assert used <= defined


def test_text_colors_meet_wcag_aa():
    pairs = [("ink", "paper"), ("muted", "paper"), ("muted", "surface"), ("conflict", "surface")]
    pairs += [("surface", name) for name in ("ink", "ink-hover", "failed", "success")]
    pairs += [(name, f"{name}-bg") for name in ("success", "failed", "untestable", "conflict")]
    pairs += [("ink", "conflict-bg"), ("ink", "line")]
    assert {
        pair: round(contrast(TOKENS[pair[0]], TOKENS[pair[1]]), 2)
        for pair in pairs
        if contrast(TOKENS[pair[0]], TOKENS[pair[1]]) < 4.5
    } == {}
    assert contrast(TOKENS["line-strong"], TOKENS["surface"]) >= 3


def test_templates_have_no_inline_styles_blocked_by_csp():
    for template in (APP / "templates").rglob("*.html"):
        assert not re.search(r"\sstyle=|<style|\son\w+=", template.read_text(encoding="utf-8")), template


def test_czech_wording_helpers():
    assert [counted(n, "test", "testy", "testů") for n in (0, 1, 2, 4, 5, 21)] == [
        "0 testů",
        "1 test",
        "2 testy",
        "4 testy",
        "5 testů",
        "21 testů",
    ]
    assert [file_size(n) for n in (512, 20480, 5 * 1024 * 1024, 1024 * 1536)] == ["512 B", "20 kB", "5 MB", "1,5 MB"]
    assert error_text(ValueError("invalid literal for int()")) == INVALID_INPUT


def test_result_form_does_not_preselect_success(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    page = main.get("/scopes/1").text
    assert page.count('type="radio" name="result"') == 3
    assert not re.search(r'name="result"[^>]*checked', page)


def test_overview_closes_blocker_only_after_successful_retest(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    assert overview(db, basic["version_id"])["headline"] == "Zbývá dokončit 1 test"
    failed = {"slot": "single", "result": "failed", "note": "", "helpdesk_url": HELPDESK, "is_blocker": "1"}
    post(main, "/scopes/1/result", failed)
    assert overview(db, basic["version_id"])["headline"] == "Nasazení brání 1 blokr"

    with db:
        withdrawn = create_version(db, "679", "incremental", basic["version_id"], [basic["scenario_id"]])
        retest = create_version(db, "680", "incremental", basic["version_id"], [basic["scenario_id"]])
    for number in (withdrawn, retest):
        scope = db.execute("SELECT id FROM version_scenarios WHERE version_id = ?", (number,)).fetchone()[0]
        if number == withdrawn:
            post(main, f"/scopes/{scope}/result", {"slot": "single", "result": "success"})
            with db:
                db.execute("UPDATE versions SET status = 'withdrawn' WHERE id = ?", (withdrawn,))
            assert overview(db, basic["version_id"])["tone"] == "blocked"
        else:
            post(main, f"/scopes/{scope}/result", {"slot": "single", "result": "success"})
    result = overview(db, basic["version_id"])
    assert result["tone"] == "done"
    assert "1 blokr už úspěšně přetestovaný" in result["facts"]


def test_overview_mentions_failures_without_blocker(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    post(main, "/scopes/1/result", {"slot": "single", "result": "failed", "helpdesk_url": HELPDESK})
    result = overview(db, basic["version_id"])
    assert result["headline"] == "Všechny testy jsou hotové a bez blokru"
    assert "1 neúspěšný výsledek bez blokru" in result["facts"]


def test_overview_does_not_reveal_half_of_blind_control(db, clients, basic):
    with db:
        activate_double_control(db, 1)
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    data = {"slot": "primary", "result": "failed", "note": "Tajné", "helpdesk_url": HELPDESK, "is_blocker": "1"}
    post(main, "/scopes/1/result", data)
    deputy = clients()
    login(deputy, "deputy.tester", DEPUTY_PASSWORD)
    for path in ("/dashboard", "/scopes/1", "/queue"):
        page = deputy.get(path).text
        assert "Tajné" not in page
        assert "state-failed" not in page
        assert "Nasazení brání" not in page


def test_expired_form_shows_page_with_security_headers(clients, basic):
    response = clients().post("/login", data={"username": "admin", "password": ADMIN_PASSWORD})
    assert response.status_code == 403
    assert "Platnost stránky vypršela" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_status_message_matches_new_status(clients, basic):
    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(admin, f"/admin/versions/{basic['version_id']}/status", {"status": "rejected"})
    assert "Verze je zamítnutá a uzamčená." in response.text
    assert "jako nasazenou" not in response.text
