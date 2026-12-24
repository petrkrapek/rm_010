import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .auth import require_admin
from .db import get_db
from .services import (
    BusinessError,
    activate_double_control,
    archive_group,
    archive_scenario,
    blocker_scenario_ids,
    create_group,
    create_scenario,
    create_scope,
    create_user,
    create_version,
    delegate_tester,
    get_family,
    get_group,
    get_scope_state,
    get_version,
    list_scope_states,
    list_users,
    remove_scope,
    reset_user_password,
    set_blocker_override,
    set_version_status,
    update_group,
    update_user,
)
from .templating import flash, render
from .wording import error_text

router = APIRouter(prefix="/admin", tags=["admin"])
AdminUser = dict[str, Any]
STATUS_CHANGED = {
    "deployed": "Verze je označená jako nasazená a uzamčená.",
    "rejected": "Verze je zamítnutá a uzamčená.",
    "withdrawn": "Verze je stažená a uzamčená.",
}


def _testers(db: sqlite3.Connection) -> list[dict[str, Any]]:
    return [user for user in list_users(db, active_only=True) if "tester" in user["roles"]]


def _int_list(values: list[Any]) -> list[int]:
    return [int(value) for value in values]


@router.get("")
def admin_index(request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    counts = {
        "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "groups": db.execute("SELECT COUNT(*) FROM groups WHERE archived_at IS NULL").fetchone()[0],
        "scenarios": db.execute("SELECT COUNT(*) FROM scenarios WHERE archived_at IS NULL").fetchone()[0],
        "versions": db.execute("SELECT COUNT(*) FROM versions WHERE status = 'open'").fetchone()[0],
    }
    return render(request, "admin/index.html", user, counts=counts)


@router.get("/users")
def users(request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    return render(request, "admin/users.html", user, users=list_users(db))


@router.post("/users/create")
async def user_create(
    request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        create_user(
            db,
            str(form.get("username", "")),
            str(form.get("display_name", "")),
            str(form.get("password", "")),
            form.getlist("roles"),
            form.get("can_change_results") == "1",
        )
        flash(request, "Účet je vytvořený. Předejte uživateli výchozí heslo, po přihlášení si ho změní.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{user_id}/update")
async def user_update(
    user_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        update_user(
            db,
            user,
            user_id,
            str(form.get("display_name", "")),
            form.getlist("roles"),
            form.get("is_active") == "1",
            form.get("can_change_results") == "1",
        )
        flash(request, "Změny účtu jsou uložené.")
    except BusinessError as error:
        flash(request, error_text(error), "error")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{user_id}/password")
async def user_password(
    user_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        reset_user_password(db, user_id, str(form.get("password", "")))
        flash(request, "Nové výchozí heslo je nastavené. Předejte ho uživateli, po přihlášení si ho změní.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse("/admin/users", status_code=303)


@router.get("/groups")
def groups(request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT id FROM groups ORDER BY archived_at IS NOT NULL, name COLLATE NOCASE").fetchall()
    items = [get_group(db, row[0]) for row in rows]
    return render(request, "admin/groups.html", user, groups=items, testers=_testers(db), users=list_users(db))


@router.post("/groups/create")
async def group_create(
    request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        create_group(
            db,
            str(form.get("name", "")),
            int(form.get("main_tester_id", "0")),
            _int_list(form.getlist("deputy_ids")),
            form.get("double_control") == "1",
        )
        flash(request, "Skupina je vytvořená.")
    except (BusinessError, ValueError, sqlite3.IntegrityError) as error:
        flash(
            request,
            str(error)
            if isinstance(error, BusinessError)
            else "Skupinu se nepodařilo vytvořit. Zkontrolujte, že skupina se stejným názvem ještě neexistuje a že má hlavního testera.",
            "error",
        )
    return RedirectResponse("/admin/groups", status_code=303)


@router.post("/groups/{group_id}/update")
async def group_update(
    group_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        update_group(
            db,
            group_id,
            str(form.get("name", "")),
            int(form.get("main_tester_id", "0")),
            _int_list(form.getlist("deputy_ids")),
            form.get("double_control") == "1",
        )
        flash(
            request,
            "Změny skupiny jsou uložené. Testy, které už v otevřených verzích mají dvojí slepou kontrolu, ji mají dál.",
        )
    except (BusinessError, ValueError, sqlite3.IntegrityError) as error:
        flash(
            request,
            str(error)
            if isinstance(error, BusinessError)
            else "Změny se neuložily. Zkontrolujte, že skupina se stejným názvem ještě neexistuje.",
            "error",
        )
    return RedirectResponse("/admin/groups", status_code=303)


@router.post("/groups/{group_id}/archive")
def group_archive(
    group_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    archive_group(db, group_id)
    flash(request, "Skupina je archivovaná. Dřívější výsledky zůstaly.")
    return RedirectResponse("/admin/groups", status_code=303)


@router.get("/scenarios")
def scenarios(request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    items = [
        dict(row)
        for row in db.execute(
            """
        SELECT s.*, g.name AS group_name, u.display_name AS creator_name
        FROM scenarios s JOIN groups g ON g.id = s.group_id JOIN users u ON u.id = s.created_by
        ORDER BY s.archived_at IS NOT NULL, g.name COLLATE NOCASE, s.name COLLATE NOCASE
        """
        ).fetchall()
    ]
    groups_active = [
        dict(row)
        for row in db.execute("SELECT * FROM groups WHERE archived_at IS NULL ORDER BY name COLLATE NOCASE").fetchall()
    ]
    return render(request, "admin/scenarios.html", user, scenarios=items, groups=groups_active)


@router.post("/scenarios/create")
async def scenario_create(
    request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        create_scenario(
            db,
            user,
            int(form.get("group_id", "0")),
            str(form.get("name", "")),
            str(form.get("description", "")),
            str(form.get("steps", "")),
            str(form.get("expected_result", "")),
        )
        flash(request, "Scénář je přidaný. Zařadil se do všech otevřených hlavních verzí.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse("/admin/scenarios", status_code=303)


@router.post("/scenarios/{scenario_id}/archive")
def scenario_archive(
    scenario_id: int,
    request: Request,
    user: AdminUser = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
):
    archive_scenario(db, scenario_id)
    flash(request, "Scénář je archivovaný. Dřívější výsledky zůstaly.")
    return RedirectResponse("/admin/scenarios", status_code=303)


@router.get("/versions")
def versions(request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)):
    items = [
        dict(row)
        for row in db.execute(
            """
        SELECT v.*, pv.number AS parent_number FROM versions v
        LEFT JOIN versions pv ON pv.id = v.parent_version_id ORDER BY v.id DESC
        """
        ).fetchall()
    ]
    return render(request, "admin/versions.html", user, versions=items)


@router.post("/versions/main")
async def version_main(
    request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        version_id = create_version(db, str(form.get("number", "")), "main", None)
        flash(request, "Hlavní verze je založená se všemi aktivními scénáři.")
        return RedirectResponse(f"/admin/versions/{version_id}", status_code=303)
    except BusinessError as error:
        flash(request, error_text(error), "error")
        return RedirectResponse("/admin/versions", status_code=303)


@router.get("/versions/incremental")
def version_incremental(
    request: Request,
    parent_id: int | None = None,
    user: AdminUser = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
):
    mains = [
        dict(row)
        for row in db.execute(
            "SELECT * FROM versions WHERE kind = 'main' AND status = 'open' ORDER BY id DESC"
        ).fetchall()
    ]
    selected_parent = next((item for item in mains if item["id"] == parent_id), mains[0] if mains else None)
    scenarios_active = [
        dict(row)
        for row in db.execute(
            """
        SELECT s.*, g.name AS group_name FROM scenarios s JOIN groups g ON g.id = s.group_id
        WHERE s.archived_at IS NULL AND g.archived_at IS NULL
        ORDER BY g.name COLLATE NOCASE, s.name COLLATE NOCASE
        """
        ).fetchall()
    ]
    blockers = blocker_scenario_ids(db, selected_parent["id"]) if selected_parent else set()
    return render(
        request,
        "admin/incremental.html",
        user,
        mains=mains,
        parent=selected_parent,
        scenarios=scenarios_active,
        blockers=blockers,
    )


@router.post("/versions/incremental")
async def version_incremental_create(
    request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        version_id = create_version(
            db,
            str(form.get("number", "")),
            "incremental",
            int(form.get("parent_version_id", "0")),
            _int_list(form.getlist("scenario_ids")),
        )
        flash(request, "Přírůstková verze je založená s vybranými scénáři.")
        return RedirectResponse(f"/admin/versions/{version_id}", status_code=303)
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
        return RedirectResponse("/admin/versions/incremental", status_code=303)


@router.get("/versions/{version_id}")
def version_detail(
    version_id: int,
    request: Request,
    user: AdminUser = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
):
    version = get_version(db, version_id)
    if not version:
        from fastapi import HTTPException

        raise HTTPException(status_code=404)
    parent = get_version(db, version["parent_version_id"]) if version["parent_version_id"] else None
    states = list_scope_states(db, version_id)
    available = [
        dict(row)
        for row in db.execute(
            """
        SELECT s.*, g.name AS group_name FROM scenarios s JOIN groups g ON g.id = s.group_id
        WHERE s.archived_at IS NULL AND g.archived_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM version_scenarios vs WHERE vs.version_id = ? AND vs.scenario_id = s.id)
        ORDER BY g.name COLLATE NOCASE, s.name COLLATE NOCASE
        """,
            (version_id,),
        ).fetchall()
    ]
    locked = version["status"] != "open" or bool(parent and parent["status"] != "open")
    main, _ = get_family(db, version_id)
    return render(
        request,
        "admin/version_detail.html",
        user,
        version=version,
        parent=parent,
        states=states,
        available=available,
        locked=locked,
        main=main,
    )


@router.post("/versions/{version_id}/scopes")
async def version_scope_add(
    version_id: int,
    request: Request,
    user: AdminUser = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
):
    form = await request.form()
    version = get_version(db, version_id)
    parent = get_version(db, version["parent_version_id"]) if version and version["parent_version_id"] else None
    try:
        if not version or version["status"] != "open" or (parent and parent["status"] != "open"):
            raise BusinessError("Verze je uzamčená, scénáře do ní přidat nelze.")
        create_scope(db, version_id, int(form.get("scenario_id", "0")))
        flash(request, "Scénář je přidaný do verze.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/admin/versions/{version_id}", status_code=303)


@router.post("/versions/{version_id}/status")
async def version_status(
    version_id: int,
    request: Request,
    user: AdminUser = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
):
    form = await request.form()
    try:
        set_version_status(
            db,
            version_id,
            str(form.get("status", "")),
            str(form.get("approver_name", "")),
            str(form.get("approval_date", "")),
        )
        flash(request, STATUS_CHANGED[str(form["status"])])
    except BusinessError as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/admin/versions/{version_id}", status_code=303)


@router.post("/scopes/{scope_id}/remove")
def scope_remove(
    scope_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    state = get_scope_state(db, scope_id)
    version_id = state["scope"]["version_id"]
    try:
        remove_scope(db, scope_id)
        flash(request, "Scénář je odebraný z verze.")
    except BusinessError as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/admin/versions/{version_id}", status_code=303)


@router.post("/scopes/{scope_id}/double")
def scope_double(
    scope_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    try:
        activate_double_control(db, scope_id)
        flash(request, "Dvojí slepá kontrola je zapnutá.")
    except BusinessError as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/scopes/{scope_id}", status_code=303)


@router.post("/scopes/{scope_id}/delegate")
async def scope_delegate(
    scope_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        delegate_tester(db, scope_id, str(form.get("slot", "")), int(form.get("user_id", "0")))
        flash(request, "Test je předaný vybranému testerovi.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/scopes/{scope_id}", status_code=303)


@router.post("/scopes/{scope_id}/blocker")
async def scope_blocker(
    scope_id: int, request: Request, user: AdminUser = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
):
    form = await request.form()
    try:
        raw = str(form.get("value", "inherit"))
        value = None if raw == "inherit" else int(raw)
        set_blocker_override(db, scope_id, user, value)
        flash(request, "Označení blokru je uložené. Změna je v historii.")
    except (BusinessError, ValueError) as error:
        flash(request, error_text(error), "error")
    return RedirectResponse(f"/scopes/{scope_id}", status_code=303)
