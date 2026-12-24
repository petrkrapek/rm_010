from conftest import ADMIN_PASSWORD, MAIN_PASSWORD, login, post


def test_admin_and_tester_pages_render(db, clients, basic):
    admin = clients()
    assert login(admin, "admin", ADMIN_PASSWORD).status_code == 303
    test_scope_id = db.execute(
        "SELECT id FROM version_scenarios WHERE version_id = ?", (basic["version_id"],)
    ).fetchone()[0]
    paths = [
        "/admin",
        "/admin/users",
        "/admin/groups",
        "/admin/scenarios",
        "/admin/versions",
        f"/admin/versions/{basic['version_id']}",
        "/admin/versions/incremental",
        f"/scopes/{test_scope_id}",
        "/reports",
        "/dashboard",
    ]
    for path in paths:
        response = admin.get(path)
        assert response.status_code == 200, path
    report = admin.get(f"/versions/{basic['version_id']}/report.pdf")
    assert report.status_code == 200
    assert report.content.startswith(b"%PDF")

    main = clients()
    login(main, "main.tester", MAIN_PASSWORD)
    assert main.get("/scenarios/new").status_code == 200


def test_empty_incremental_scope_rolls_back_version(db, clients, basic):
    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(
        admin,
        "/admin/versions/incremental",
        {"number": "681", "parent_version_id": str(basic["version_id"]), "scenario_ids": []},
    )
    assert "alespoň jeden scénář" in response.text
    assert db.execute("SELECT 1 FROM versions WHERE number = '681'").fetchone() is None


def test_viewer_cannot_receive_result_change_permission(db, clients, basic):
    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(
        admin,
        "/admin/users/create",
        {
            "username": "viewer.perm",
            "display_name": "Viewer Perm",
            "password": "viewer-password-123",
            "roles": ["viewer"],
            "can_change_results": "1",
        },
    )
    assert "pouze administrátorovi nebo testerovi" in response.text
    assert db.execute("SELECT 1 FROM users WHERE username = 'viewer.perm'").fetchone() is None


def test_incremental_cannot_be_created_for_locked_main(db, clients, basic):
    with db:
        db.execute(
            "UPDATE versions SET status = 'deployed', approver_name = 'Náměstek', approval_date = '2026-12-22' WHERE id = ?",
            (basic["version_id"],),
        )
    admin = clients()
    login(admin, "admin", ADMIN_PASSWORD)
    response = post(
        admin,
        "/admin/versions/incremental",
        {
            "number": "682",
            "parent_version_id": str(basic["version_id"]),
            "scenario_ids": [str(basic["scenario_id"])],
        },
    )
    assert "pouze pro otevřenou hlavní verzi" in response.text
    assert db.execute("SELECT 1 FROM versions WHERE number = '682'").fetchone() is None
