import secrets
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .admin import router as admin_router
from .auth import require_report_access, require_tester, require_user
from .config import Settings
from .db import Database, get_db
from .overview import build_overview
from .services import (
    BusinessError,
    available_slot,
    can_view_scope,
    change_own_password,
    create_scenario,
    current_main_version,
    decider_id,
    get_family,
    get_scope_state,
    get_user,
    is_group_member,
    list_attachments,
    list_scope_states,
    list_users,
    prepare_attachments,
    resolve_conflict,
    store_attachments,
    submit_result,
    visible_assignments,
)
from .templating import flash, render
from .wording import INVALID_INPUT, error_text, file_size


def _safe_next(value: str) -> str:
    return value if value.startswith("/") and not value.startswith("//") else "/dashboard"


def _secured(response: Response) -> Response:
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return response


def _session_user(request: Request) -> dict[str, Any] | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    connection = request.app.state.database.connect()
    try:
        return get_user(connection, user_id)
    finally:
        connection.close()


def _open_states(db: sqlite3.Connection) -> list[dict[str, Any]]:
    versions = db.execute(
        """
        SELECT v.id FROM versions v
        LEFT JOIN versions pv ON pv.id = v.parent_version_id
        WHERE v.status = 'open' AND (v.parent_version_id IS NULL OR pv.status = 'open')
        ORDER BY v.id
        """
    ).fetchall()
    return [state for version in versions for state in list_scope_states(db, version["id"])]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    database = Database(settings.database_path)
    database.initialize()
    with database.connect() as connection:
        from .services import bootstrap_admin

        bootstrap_admin(
            connection,
            settings.admin_username,
            settings.admin_password,
            settings.admin_display_name,
        )

    app = FastAPI(title="Release Manager", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.database = database
    app.state.settings = settings

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        if request.method == "POST":
            content_length = int(request.headers.get("content-length", "0"))
            if content_length > settings.max_upload_bytes * 5 + 1024 * 1024:
                return _secured(
                    render(
                        request,
                        "error.html",
                        _session_user(request),
                        status_code=413,
                        status=413,
                        title="Snímky jsou příliš velké",
                        message=f"Přiložte nejvýše 5 obrázků, každý do {file_size(settings.max_upload_bytes)}. Výsledek se neuložil.",
                    )
                )
            await request.body()
            form = await request.form()
            expected = request.session.get("csrf_token", "")
            supplied = str(form.get("csrf_token", ""))
            if not expected or not supplied or not secrets.compare_digest(expected, supplied):
                return _secured(
                    render(
                        request,
                        "error.html",
                        _session_user(request),
                        status_code=403,
                        status=403,
                        title="Platnost stránky vypršela",
                        message="Formulář se neodeslal. Vraťte se o krok zpět, obnovte stránku a odešlete ho znovu.",
                    )
                )
        return _secured(await call_next(request))

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="rm_session",
        max_age=settings.session_hours * 3600,
        same_site="lax",
        https_only=settings.secure_cookies,
    )
    app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")

    @app.exception_handler(401)
    async def unauthorized(request: Request, error: HTTPException):
        target = quote(str(request.url.path), safe="/")
        return RedirectResponse(f"/login?next={target}", status_code=303)

    @app.exception_handler(403)
    async def forbidden(request: Request, error: HTTPException):
        return render(
            request,
            "error.html",
            _session_user(request),
            status_code=403,
            status=403,
            title="Sem nemáte přístup",
            message="Vaše role tuto stránku nebo akci nepovoluje. Pokud ji potřebujete, požádejte administrátora o změnu role.",
        )

    @app.exception_handler(404)
    async def not_found(request: Request, error: HTTPException):
        return render(
            request,
            "error.html",
            _session_user(request),
            status_code=404,
            status=404,
            title="Stránka tu není",
            message="Adresa je neúplná nebo stránka už neexistuje.",
        )

    @app.exception_handler(BusinessError)
    async def business_error(request: Request, error: BusinessError):
        return render(
            request,
            "error.html",
            _session_user(request),
            status_code=400,
            status=400,
            title="Akci se nepodařilo dokončit",
            message=str(error),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return render(
            request,
            "error.html",
            _session_user(request),
            status_code=400,
            status=400,
            title="Akci se nepodařilo dokončit",
            message=INVALID_INPUT,
        )

    @app.get("/login")
    def login(request: Request, next: str = "/dashboard"):
        if request.session.get("user_id"):
            return RedirectResponse("/dashboard", status_code=303)
        return render(request, "login.html", next=_safe_next(next))

    @app.post("/login")
    async def login_submit(request: Request, db: sqlite3.Connection = Depends(get_db)):
        from .services import authenticate

        form = await request.form()
        user = authenticate(db, str(form.get("username", "")), str(form.get("password", "")))
        if not user:
            return render(
                request,
                "login.html",
                next=_safe_next(str(form.get("next", "/dashboard"))),
                error="Přihlášení se nezdařilo. Zkontrolujte jméno a heslo. Pokud potíže trvají, může být účet deaktivovaný, obraťte se na administrátora.",
                status_code=401,
            )
        request.session.clear()
        request.session["user_id"] = user["id"]
        from .security import new_csrf_token

        request.session["csrf_token"] = new_csrf_token()
        return RedirectResponse(_safe_next(str(form.get("next", "/dashboard"))), status_code=303)

    @app.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @app.get("/")
    def index(user: dict[str, Any] = Depends(require_user)):
        return RedirectResponse("/dashboard", status_code=303)

    @app.get("/account/password")
    def password_form(request: Request, user: dict[str, Any] = Depends(require_user)):
        return render(request, "password.html", user)

    @app.post("/account/password")
    async def password_submit(
        request: Request, user: dict[str, Any] = Depends(require_user), db: sqlite3.Connection = Depends(get_db)
    ):
        form = await request.form()
        new_password = str(form.get("new_password", ""))
        if new_password != str(form.get("confirm_password", "")):
            flash(request, "Nová hesla se neshodují. Zadejte je znovu.", "error")
        else:
            try:
                change_own_password(
                    db,
                    user["id"],
                    str(form.get("current_password", "")),
                    new_password,
                )
                fresh_user = get_user(db, user["id"])
                request.session["user_id"] = fresh_user["id"]
                flash(request, "Heslo je změněné.")
                return RedirectResponse("/dashboard", status_code=303)
            except BusinessError as error:
                flash(request, error_text(error), "error")
        return RedirectResponse("/account/password", status_code=303)

    @app.get("/dashboard")
    def dashboard(
        request: Request, user: dict[str, Any] = Depends(require_user), db: sqlite3.Connection = Depends(get_db)
    ):
        main = current_main_version(db)
        if not main:
            return render(request, "dashboard.html", user, main=None, versions=[], overview=None, scope_access={})
        main, family = get_family(db, main["id"])
        versions = [{"version": version, "states": list_scope_states(db, version["id"])} for version in family]
        scope_access = {
            state["scope"]["id"]: can_view_scope(db, state, user) for item in versions for state in item["states"]
        }
        return render(
            request,
            "dashboard.html",
            user,
            main=main,
            versions=versions,
            overview=build_overview(main, versions),
            scope_access=scope_access,
        )

    @app.get("/queue")
    def queue(
        request: Request, user: dict[str, Any] = Depends(require_tester), db: sqlite3.Connection = Depends(get_db)
    ):
        states = _open_states(db)
        waiting = [state for state in states if not state["completed"] and available_slot(db, state, user)]
        confirmed_by_id = {
            state["scope"]["id"]: state
            for state in states
            if any(item["tester_id"] == user["id"] and item["result"] for item in state["assignments"])
        }
        if user["can_change_results"]:
            for state in states:
                if visible_assignments(state, user):
                    confirmed_by_id[state["scope"]["id"]] = state
        waiting.sort(
            key=lambda state: (
                state["scope"]["group_name"],
                state["scope"]["version_number"],
                state["scope"]["scenario_name"],
            )
        )
        confirmed = sorted(
            confirmed_by_id.values(), key=lambda state: (state["scope"]["group_name"], state["scope"]["scenario_name"])
        )
        return render(request, "queue.html", user, waiting=waiting, confirmed=confirmed)

    @app.get("/scopes/{scope_id}")
    def scope_detail(
        scope_id: int,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        db: sqlite3.Connection = Depends(get_db),
    ):
        state = get_scope_state(db, scope_id)
        if not can_view_scope(db, state, user):
            raise HTTPException(status_code=403)
        visible = visible_assignments(state, user)
        visible_ids = [item["id"] for item in visible]
        attachments = list_attachments(db, visible_ids)
        history: list[dict[str, Any]] = []
        if visible_ids and ("admin" in user["roles"] or user["can_change_results"]):
            placeholders = ",".join("?" for _ in visible_ids)
            history = [
                dict(row)
                for row in db.execute(
                    f"""
                    SELECT h.*, u.display_name AS changed_by_name
                    FROM result_history h JOIN users u ON u.id = h.changed_by
                    WHERE h.assignment_id IN ({placeholders}) ORDER BY h.changed_at, h.id
                    """,
                    visible_ids,
                ).fetchall()
            ]
        blocker_history = []
        testers = []
        if "admin" in user["roles"]:
            blocker_history = [
                dict(row)
                for row in db.execute(
                    """
                SELECT h.*, u.display_name AS changed_by_name FROM blocker_override_history h
                JOIN users u ON u.id = h.changed_by WHERE h.version_scenario_id = ? ORDER BY h.changed_at, h.id
                """,
                    (scope_id,),
                ).fetchall()
            ]
            testers = [item for item in list_users(db, active_only=True) if "tester" in item["roles"]]
        return render(
            request,
            "scope.html",
            user,
            state=state,
            visible=visible,
            attachments=attachments,
            history=history,
            blocker_history=blocker_history,
            testers=testers,
            slot=available_slot(db, state, user),
            decider=decider_id(db, state) if state["status"] == "conflict" else None,
            can_edit=bool(user["can_change_results"] and ({"admin", "tester"} & set(user["roles"]))),
        )

    @app.post("/scopes/{scope_id}/result")
    async def scope_result(
        scope_id: int,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        db: sqlite3.Connection = Depends(get_db),
    ):
        form = await request.form()
        try:
            files = prepare_attachments(form.getlist("attachments"), request.app.state.settings.max_upload_bytes)
            assignment_raw = str(form.get("assignment_id", ""))
            assignment_id = int(assignment_raw) if assignment_raw else None
            slot = str(form.get("slot", "")) or None
            assignment_id = submit_result(
                db,
                scope_id,
                user,
                str(form.get("result", "")),
                str(form.get("note", "")),
                str(form.get("helpdesk_url", "")),
                form.get("is_blocker") == "1",
                slot=slot,
                assignment_id=assignment_id,
            )
            store_attachments(db, assignment_id, request.app.state.settings.attachment_dir, files)
            flash(
                request,
                "Výsledek je potvrzený."
                if not assignment_raw
                else "Výsledek je změněný. Původní hodnota zůstala v historii.",
            )
        except (BusinessError, ValueError) as error:
            flash(request, error_text(error), "error")
        return RedirectResponse(f"/scopes/{scope_id}", status_code=303)

    @app.post("/scopes/{scope_id}/resolution")
    async def scope_resolution(
        scope_id: int,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        db: sqlite3.Connection = Depends(get_db),
    ):
        form = await request.form()
        try:
            resolve_conflict(
                db,
                scope_id,
                user,
                str(form.get("final_result", "")),
                str(form.get("final_note", "")),
                form.get("final_is_blocker") == "1",
            )
            flash(request, "Rozpor je rozhodnutý.")
        except BusinessError as error:
            flash(request, error_text(error), "error")
        return RedirectResponse(f"/scopes/{scope_id}", status_code=303)

    @app.get("/attachments/{attachment_id}")
    def attachment(
        attachment_id: int,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        db: sqlite3.Connection = Depends(get_db),
    ):
        row = db.execute("SELECT * FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404)
        assignment = db.execute("SELECT * FROM test_assignments WHERE id = ?", (row["assignment_id"],)).fetchone()
        state = get_scope_state(db, assignment["version_scenario_id"])
        visible_ids = {item["id"] for item in visible_assignments(state, user)}
        if not can_view_scope(db, state, user) or assignment["id"] not in visible_ids:
            raise HTTPException(status_code=403)
        path = request.app.state.settings.attachment_dir / row["stored_name"]
        if not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(path, media_type=row["content_type"], filename=row["original_name"])

    @app.get("/scenarios/new")
    def scenario_new(
        request: Request, user: dict[str, Any] = Depends(require_tester), db: sqlite3.Connection = Depends(get_db)
    ):
        groups = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM groups WHERE archived_at IS NULL ORDER BY name COLLATE NOCASE"
            ).fetchall()
        ]
        if "admin" not in user["roles"]:
            groups = [group for group in groups if is_group_member(db, group["id"], user["id"])]
        return render(request, "scenario_form.html", user, groups=groups)

    @app.post("/scenarios/new")
    async def scenario_create(
        request: Request, user: dict[str, Any] = Depends(require_tester), db: sqlite3.Connection = Depends(get_db)
    ):
        form = await request.form()
        try:
            scenario_id = create_scenario(
                db,
                user,
                int(form.get("group_id", "0")),
                str(form.get("name", "")),
                str(form.get("description", "")),
                str(form.get("steps", "")),
                str(form.get("expected_result", "")),
            )
            flash(request, "Scénář je přidaný. Zařadil se do všech otevřených hlavních verzí.")
            return RedirectResponse(f"/queue?created={scenario_id}", status_code=303)
        except (BusinessError, ValueError) as error:
            flash(request, error_text(error), "error")
            return RedirectResponse("/scenarios/new", status_code=303)

    @app.get("/reports")
    def reports(
        request: Request,
        user: dict[str, Any] = Depends(require_report_access),
        db: sqlite3.Connection = Depends(get_db),
    ):
        versions = [
            dict(row) for row in db.execute("SELECT * FROM versions WHERE kind = 'main' ORDER BY id DESC").fetchall()
        ]
        return render(request, "reports.html", user, versions=versions)

    @app.get("/versions/{version_id}/report.pdf")
    def report_pdf(
        version_id: int, user: dict[str, Any] = Depends(require_report_access), db: sqlite3.Connection = Depends(get_db)
    ):
        from .pdf import build_report

        main, _ = get_family(db, version_id)
        content = build_report(db, main["id"])
        return Response(
            content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="RM_{main["number"]}_report.pdf"'},
        )

    app.include_router(admin_router)
    return app


app = create_app()
