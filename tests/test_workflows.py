import re

from conftest import ADMIN_PASSWORD, DEPUTY_PASSWORD, MAIN_PASSWORD, VIEWER_PASSWORD, login, post

from app.services import (
    activate_double_control,
    create_user,
    create_version,
    decider_id,
    delegate_tester,
    get_scope_state,
)


def scope_id(db, version_id: int, scenario_id: int) -> int:
    return db.execute(
        "SELECT id FROM version_scenarios WHERE version_id = ? AND scenario_id = ?",
        (version_id, scenario_id),
    ).fetchone()[0]


def test_login_password_change_csrf_and_role_permissions(app, db, clients):
    admin = clients()
    assert login(admin, "admin", ADMIN_PASSWORD).status_code == 303
    response = admin.get("/dashboard", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/account/password"

    response = post(
        admin,
        "/account/password",
        {"current_password": ADMIN_PASSWORD, "new_password": "short", "confirm_password": "short"},
    )
    assert "12 znaků" in response.text
    response = post(
        admin,
        "/account/password",
        {
            "current_password": ADMIN_PASSWORD,
            "new_password": "admin-new-password",
            "confirm_password": "admin-new-password",
        },
        follow=False,
    )
    assert response.status_code == 303
    assert admin.get("/admin/users").status_code == 200

    response = post(
        admin,
        "/admin/users/create",
        {
            "username": "read.only",
            "display_name": "Read Only",
            "password": "viewer-password-123",
            "roles": ["viewer"],
        },
        follow=False,
    )
    assert response.status_code == 303
    viewer_id = db.execute("SELECT id FROM users WHERE username = 'read.only'").fetchone()[0]
    with db:
        db.execute("UPDATE users SET must_change_password = 0 WHERE id = ?", (viewer_id,))
    viewer = clients()
    assert login(viewer, "read.only", "viewer-password-123").status_code == 303
    assert viewer.get("/admin/users").status_code == 403
    assert viewer.get("/reports").status_code == 200
    assert admin.post("/admin/versions/main", data={"number": "100"}).status_code == 403


def test_deputy_can_test_anytime_and_actual_author_is_recorded(db, clients, basic):
    deputy = clients()
    assert login(deputy, "deputy.tester", DEPUTY_PASSWORD).status_code == 303
    response = deputy.get("/queue")
    assert response.status_code == 200
    assert "Přihlášení uživatele" in response.text
    test_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
    response = post(
        deputy,
        f"/scopes/{test_scope_id}/result",
        {"slot": "single", "result": "success", "note": "Provedl zástup", "helpdesk_url": ""},
        follow=False,
    )
    assert response.status_code == 303
    assignment = db.execute(
        "SELECT a.tester_id, r.result FROM test_assignments a JOIN test_results r ON r.assignment_id = a.id WHERE a.version_scenario_id = ?",
        (test_scope_id,),
    ).fetchone()
    assert assignment["tester_id"] == basic["deputy_id"]
    assert assignment["result"] == "success"

    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    detail = main.get(f"/scopes/{test_scope_id}")
    assert "Zástupce Tester" in detail.text
    assert "Provedl zástup" in detail.text


def test_failed_requires_helpdesk_and_blocker_prefills_concurrent_incrementals(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    test_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {"slot": "single", "result": "failed", "note": "Chyba", "helpdesk_url": ""},
    )
    assert "chybí platný odkaz na požadavek v helpdesku" in response.text
    assert db.execute("SELECT COUNT(*) FROM test_results").fetchone()[0] == 0

    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {
            "slot": "single",
            "result": "failed",
            "note": "Chyba při přihlášení",
            "helpdesk_url": "https://helpdesk.example.test/HD-123",
            "is_blocker": "1",
        },
        follow=False,
    )
    assert response.status_code == 303
    result = db.execute("SELECT result, is_blocker FROM test_results").fetchone()
    assert tuple(result) == ("failed", 1)

    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    form = admin.get(f"/admin/versions/incremental?parent_id={basic['version_id']}")
    assert form.status_code == 200
    assert re.search(rf'value="{basic["scenario_id"]}"\s+checked', form.text)
    for number in ("679", "680"):
        response = post(
            admin,
            "/admin/versions/incremental",
            {
                "number": number,
                "parent_version_id": str(basic["version_id"]),
                "scenario_ids": [str(basic["scenario_id"])],
            },
            follow=False,
        )
        assert response.status_code == 303
    incrementals = db.execute(
        "SELECT number FROM versions WHERE kind = 'incremental' AND parent_version_id = ? ORDER BY number",
        (basic["version_id"],),
    ).fetchall()
    assert [row[0] for row in incrementals] == ["679", "680"]


def test_double_blind_attachments_conflict_resolution_and_pdf(db, clients, basic):
    test_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
    with db:
        activate_double_control(db, test_scope_id)
    image = b"\x89PNG\r\n\x1a\ntest-image"
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {"slot": "primary", "result": "success", "note": "Tajnání poznámka hlavního", "helpdesk_url": ""},
        files={"attachments": ("screen.png", image, "image/png")},
        follow=False,
    )
    assert response.status_code == 303
    attachment_id = db.execute("SELECT id FROM attachments").fetchone()[0]

    deputy = clients()
    login(deputy, "deputy.tester", DEPUTY_PASSWORD)
    hidden = deputy.get(f"/scopes/{test_scope_id}")
    assert hidden.status_code == 200
    assert "Tajnání poznámka hlavního" not in hidden.text
    assert "Tajnání poznámka hlavního" not in deputy.get("/dashboard").text
    assert deputy.get(f"/attachments/{attachment_id}").status_code == 403

    response = post(
        deputy,
        f"/scopes/{test_scope_id}/result",
        {
            "slot": "secondary",
            "result": "failed",
            "note": "Poznámka zástupce",
            "helpdesk_url": "https://helpdesk.example.test/HD-456",
            "is_blocker": "1",
        },
        follow=False,
    )
    assert response.status_code == 303
    assert deputy.get(f"/attachments/{attachment_id}").content == image
    state = get_scope_state(db, test_scope_id)
    assert state["status"] == "conflict"
    assert decider_id(db, state) == basic["main_id"]

    detail = main.get(f"/scopes/{test_scope_id}")
    assert "Tajnání poznámka hlavního" in detail.text
    assert "Poznámka zástupce" in detail.text
    response = post(
        main,
        f"/scopes/{test_scope_id}/resolution",
        {"final_result": "failed", "final_note": "Rozhodnuto hlavním testerem", "final_is_blocker": "1"},
        follow=False,
    )
    assert response.status_code == 303
    state = get_scope_state(db, test_scope_id)
    assert state["status"] == "failed"
    assert state["completed"] is True
    assert state["resolution"]["final_note"] == "Rozhodnuto hlavním testerem"

    viewer = clients()
    login(viewer, "viewer", VIEWER_PASSWORD)
    assert viewer.get(f"/scopes/{test_scope_id}").status_code == 403
    assert viewer.get(f"/attachments/{attachment_id}").status_code == 403
    assert f'href="/scopes/{test_scope_id}"' not in viewer.get("/dashboard").text
    report = viewer.get(f"/versions/{basic['version_id']}/report.pdf")
    assert report.status_code == 200
    assert report.content.startswith(b"%PDF")
    assert "attachment" in report.headers["content-disposition"]


def test_confirmed_result_change_requires_permission_is_audited_and_locked(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    test_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
    post(
        main,
        f"/scopes/{test_scope_id}/result",
        {"slot": "single", "result": "success", "note": "Původní", "helpdesk_url": ""},
        follow=False,
    )
    assignment_id = db.execute("SELECT assignment_id FROM test_results").fetchone()[0]
    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {
            "assignment_id": str(assignment_id),
            "result": "failed",
            "note": "Změna",
            "helpdesk_url": "https://helpdesk.example.test/HD-789",
        },
    )
    assert "Nemáte oprávnění" in response.text
    assert db.execute("SELECT COUNT(*) FROM result_history").fetchone()[0] == 0

    with db:
        db.execute("UPDATE users SET can_change_results = 1 WHERE id = ?", (basic["main_id"],))
    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {
            "assignment_id": str(assignment_id),
            "result": "failed",
            "note": "Změna",
            "helpdesk_url": "https://helpdesk.example.test/HD-789",
            "is_blocker": "1",
        },
        follow=False,
    )
    assert response.status_code == 303
    history = db.execute("SELECT old_result, new_result, old_note, new_note FROM result_history").fetchone()
    assert tuple(history) == ("success", "failed", "Původní", "Změna")

    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(
        admin,
        f"/admin/versions/{basic['version_id']}/status",
        {"status": "deployed", "approver_name": "Náměstek IT", "approval_date": "2026-12-22"},
        follow=False,
    )
    assert response.status_code == 303
    response = post(
        main,
        f"/scopes/{test_scope_id}/result",
        {
            "assignment_id": str(assignment_id),
            "result": "success",
            "note": "Další změna",
            "helpdesk_url": "",
        },
    )
    assert "uzamčená" in response.text
    assert db.execute("SELECT COUNT(*) FROM result_history").fetchone()[0] == 1
    report = admin.get(f"/versions/{basic['version_id']}/report.pdf")
    assert report.status_code == 200
    assert report.content.startswith(b"%PDF")


def test_new_scenario_enters_open_main_and_archive_preserves_history(db, clients, basic):
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    original_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
    post(
        main,
        f"/scopes/{original_scope_id}/result",
        {"slot": "single", "result": "success", "note": "Hotovo", "helpdesk_url": ""},
        follow=False,
    )
    response = post(
        main,
        "/scenarios/new",
        {
            "group_id": str(basic["group_id"]),
            "name": "Nový scénář",
            "description": "Přidaný během testování",
            "steps": "Krok",
            "expected_result": "Výsledek",
        },
        follow=False,
    )
    assert response.status_code == 303
    new_scenario_id = db.execute("SELECT id FROM scenarios WHERE name = 'Nový scénář'").fetchone()[0]
    assert scope_id(db, basic["version_id"], new_scenario_id)

    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(admin, f"/admin/scenarios/{basic['scenario_id']}/archive", follow=False)
    assert response.status_code == 303
    with db:
        new_version_id = create_version(db, "679", "main", None)
    scoped = db.execute("SELECT scenario_id FROM version_scenarios WHERE version_id = ?", (new_version_id,)).fetchall()
    assert [row[0] for row in scoped] == [new_scenario_id]
    assert get_scope_state(db, original_scope_id)["status"] == "success"


def test_ad_hoc_primary_delegation_moves_conflict_decision_to_official_deputy(db, clients, basic):
    with db:
        other_id = create_user(db, "other.tester", "Delegovaný Tester", "other-password-123", ["tester"])
        db.execute("UPDATE users SET must_change_password = 0 WHERE id = ?", (other_id,))
        test_scope_id = scope_id(db, basic["version_id"], basic["scenario_id"])
        activate_double_control(db, test_scope_id)
        delegate_tester(db, test_scope_id, "primary", other_id)

    other = clients()
    login(other, "other.tester", "other-password-123")
    post(
        other,
        f"/scopes/{test_scope_id}/result",
        {"slot": "primary", "result": "success", "note": "Delegováno", "helpdesk_url": ""},
        follow=False,
    )
    deputy = clients()
    login(deputy, "deputy.tester", DEPUTY_PASSWORD)
    post(
        deputy,
        f"/scopes/{test_scope_id}/result",
        {
            "slot": "secondary",
            "result": "failed",
            "note": "Nesouhlas",
            "helpdesk_url": "https://helpdesk.example.test/HD-999",
        },
        follow=False,
    )
    state = get_scope_state(db, test_scope_id)
    assert state["status"] == "conflict"
    assert decider_id(db, state) == basic["deputy_id"]

    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    response = post(
        main, f"/scopes/{test_scope_id}/resolution", {"final_result": "success", "final_note": "Neoprávněně"}
    )
    assert "pouze určený hlavní tester nebo oficiální zástup" in response.text
    response = post(
        deputy,
        f"/scopes/{test_scope_id}/resolution",
        {"final_result": "failed", "final_note": "Rozhodl oficiální zástup"},
        follow=False,
    )
    assert response.status_code == 303
    assert get_scope_state(db, test_scope_id)["resolution"]["decided_by"] == basic["deputy_id"]


def test_dashboard_highlights_tests_over_two_day_deadline(db, clients, basic):
    with db:
        db.execute("UPDATE versions SET deadline = '2000-01-01T00:00:00+00:00' WHERE id = ?", (basic["version_id"],))
    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    response = main.get("/dashboard")
    assert response.status_code == 200
    assert "Neprovedený, po termínu" in response.text
    assert "1 test po termínu" in response.text
