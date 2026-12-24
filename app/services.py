import re
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from .db import iso_deadline, iso_now, utc_now
from .errors import BusinessError
from .security import hash_password, verify_password
from .wording import file_size

ROLES = {"admin", "tester", "viewer"}
RESULTS = {"success", "failed", "untestable"}
RESULT_LABELS = {
    "success": "Úspěšný",
    "failed": "Neúspěšný",
    "untestable": "Nelze otestovat",
    "pending": "Neprovedený",
    "conflict": "Rozpor",
}
ROLE_LABELS = {"admin": "Administrátor", "tester": "Tester", "viewer": "Dohled"}
VERSION_STATUS_LABELS = {
    "open": "Otevřená",
    "deployed": "Nasazená",
    "rejected": "Zamítnutá",
    "withdrawn": "Stažená",
}
SLOT_LABELS = {"single": "Test", "primary": "Hlavní tester", "secondary": "Zástupce"}
ALLOWED_ATTACHMENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def transactional(function):
    @wraps(function)
    def wrapper(db: sqlite3.Connection, *args, **kwargs):
        savepoint = f"rm_{uuid4().hex}"
        db.execute(f"SAVEPOINT {savepoint}")
        try:
            result = function(db, *args, **kwargs)
        except Exception:
            db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            db.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        db.execute(f"RELEASE SAVEPOINT {savepoint}")
        return result

    return wrapper


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def get_user(db: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return None
    user = dict(row)
    user["roles"] = [
        item[0]
        for item in db.execute("SELECT role FROM user_roles WHERE user_id = ? ORDER BY role", (user_id,)).fetchall()
    ]
    return user


def get_user_by_username(db: sqlite3.Connection, username: str) -> dict[str, Any] | None:
    row = db.execute("SELECT id FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
    return get_user(db, row[0]) if row else None


def list_users(db: sqlite3.Connection, active_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT id FROM users"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY display_name COLLATE NOCASE"
    return [get_user(db, row[0]) for row in db.execute(sql).fetchall()]


@transactional
def bootstrap_admin(db: sqlite3.Connection, username: str, password: str | None, display_name: str) -> None:
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    if not password:
        raise RuntimeError("RM_ADMIN_PASSWORD is required to create the first administrator")
    now = iso_now()
    cursor = db.execute(
        """
        INSERT INTO users
            (username, display_name, password_hash, must_change_password, created_at, updated_at)
        VALUES (?, ?, ?, 1, ?, ?)
        """,
        (username, display_name, hash_password(password), now, now),
    )
    db.execute("INSERT INTO user_roles (user_id, role) VALUES (?, 'admin')", (cursor.lastrowid,))


def authenticate(db: sqlite3.Connection, username: str, password: str) -> dict[str, Any] | None:
    user = get_user_by_username(db, username)
    if not user or not user["is_active"] or not verify_password(password, user["password_hash"]):
        return None
    return user


@transactional
def create_user(
    db: sqlite3.Connection,
    username: str,
    display_name: str,
    password: str,
    roles: Iterable[str],
    can_change_results: bool = False,
) -> int:
    username = username.strip()
    display_name = display_name.strip()
    role_set = set(roles)
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,64}", username):
        raise BusinessError(
            "Uživatelské jméno musí mít 3–64 znaků: písmena bez diakritiky, číslice, tečku, pomlčku nebo podtržítko."
        )
    if not display_name:
        raise BusinessError("Zadejte jméno a příjmení uživatele.")
    if not role_set or not role_set <= ROLES:
        raise BusinessError("Vyberte alespoň jednu roli.")
    if can_change_results and not (role_set & {"admin", "tester"}):
        raise BusinessError(
            "Měnit potvrzené výsledky lze povolit pouze administrátorovi nebo testerovi. Přidejte účtu jednu z těchto rolí."
        )
    if get_user_by_username(db, username):
        raise BusinessError("Toto uživatelské jméno už někdo používá. Zvolte jiné.")
    now = iso_now()
    cursor = db.execute(
        """
        INSERT INTO users
            (username, display_name, password_hash, can_change_results, must_change_password, created_at, updated_at)
        VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (username, display_name, hash_password(password), int(can_change_results), now, now),
    )
    user_id = cursor.lastrowid
    for role in sorted(role_set):
        db.execute("INSERT INTO user_roles (user_id, role) VALUES (?, ?)", (user_id, role))
    return user_id


@transactional
def update_user(
    db: sqlite3.Connection,
    actor: dict[str, Any],
    user_id: int,
    display_name: str,
    roles: Iterable[str],
    is_active: bool,
    can_change_results: bool,
) -> None:
    user = get_user(db, user_id)
    if not user:
        raise BusinessError("Uživatel neexistuje.")
    role_set = set(roles)
    if not display_name.strip() or not role_set or not role_set <= ROLES:
        raise BusinessError("Zadejte jméno a příjmení a vyberte alespoň jednu roli.")
    if can_change_results and not (role_set & {"admin", "tester"}):
        raise BusinessError(
            "Měnit potvrzené výsledky lze povolit pouze administrátorovi nebo testerovi. Přidejte účtu jednu z těchto rolí."
        )
    if user_id == actor["id"] and (not is_active or "admin" not in role_set):
        raise BusinessError(
            "Vlastnímu účtu nemůžete odebrat roli Administrátor ani ho deaktivovat. Požádejte jiného administrátora."
        )
    if "admin" in user["roles"] and (not is_active or "admin" not in role_set):
        other_admins = db.execute(
            """
            SELECT COUNT(*) FROM users u
            JOIN user_roles ur ON ur.user_id = u.id
            WHERE ur.role = 'admin' AND u.is_active = 1 AND u.id != ?
            """,
            (user_id,),
        ).fetchone()[0]
        if not other_admins:
            raise BusinessError(
                "Toto je poslední aktivní administrátor. Nejdřív přidělte roli Administrátor jinému účtu."
            )
    db.execute(
        """
        UPDATE users
        SET display_name = ?, is_active = ?, can_change_results = ?, updated_at = ?
        WHERE id = ?
        """,
        (display_name.strip(), int(is_active), int(can_change_results), iso_now(), user_id),
    )
    db.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
    for role in sorted(role_set):
        db.execute("INSERT INTO user_roles (user_id, role) VALUES (?, ?)", (user_id, role))


@transactional
def reset_user_password(db: sqlite3.Connection, user_id: int, password: str) -> None:
    db.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 1, updated_at = ? WHERE id = ?",
        (hash_password(password), iso_now(), user_id),
    )


@transactional
def change_own_password(db: sqlite3.Connection, user_id: int, current: str, new: str) -> None:
    user = get_user(db, user_id)
    if not user or not verify_password(current, user["password_hash"]):
        raise BusinessError("Současné heslo nesouhlasí. Zadejte ho znovu.")
    if len(new) < 12:
        raise BusinessError("Nové heslo je příliš krátké. Zadejte nejméně 12 znaků.")
    if verify_password(new, user["password_hash"]):
        raise BusinessError("Nové heslo je stejné jako současné. Zvolte jiné.")
    db.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
        (hash_password(new), iso_now(), user_id),
    )


def is_deputy(db: sqlite3.Connection, group_id: int, user_id: int) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM group_deputies WHERE group_id = ? AND user_id = ?",
            (group_id, user_id),
        ).fetchone()
        is not None
    )


def is_group_member(db: sqlite3.Connection, group_id: int, user_id: int) -> bool:
    group = db.execute("SELECT main_tester_id FROM groups WHERE id = ?", (group_id,)).fetchone()
    return bool(group and (group["main_tester_id"] == user_id or is_deputy(db, group_id, user_id)))


def get_group(db: sqlite3.Connection, group_id: int) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
    if not row:
        return None
    group = dict(row)
    group["deputy_ids"] = [
        item[0]
        for item in db.execute(
            "SELECT user_id FROM group_deputies WHERE group_id = ? ORDER BY user_id", (group_id,)
        ).fetchall()
    ]
    return group


@transactional
def create_group(
    db: sqlite3.Connection, name: str, main_tester_id: int, deputy_ids: Iterable[int], double_control: bool = False
) -> int:
    testers = {user["id"]: user for user in list_users(db, active_only=True) if "tester" in user["roles"]}
    if main_tester_id not in testers:
        raise BusinessError("Vyberte hlavního testera. Musí mít aktivní účet a roli Tester.")
    deputies = set(deputy_ids)
    if not deputies <= set(testers) or main_tester_id in deputies:
        raise BusinessError(
            "Hlavní tester nemůže být zároveň zástupcem a zástupci musí mít aktivní účet s rolí Tester."
        )
    if not name.strip():
        raise BusinessError("Zadejte název skupiny.")
    cursor = db.execute(
        "INSERT INTO groups (name, main_tester_id, double_control, created_at) VALUES (?, ?, ?, ?)",
        (name.strip(), main_tester_id, int(double_control), iso_now()),
    )
    group_id = cursor.lastrowid
    for user_id in sorted(deputies):
        db.execute("INSERT INTO group_deputies (group_id, user_id) VALUES (?, ?)", (group_id, user_id))
    return group_id


@transactional
def update_group(
    db: sqlite3.Connection,
    group_id: int,
    name: str,
    main_tester_id: int,
    deputy_ids: Iterable[int],
    double_control: bool,
) -> None:
    group = get_group(db, group_id)
    if not group or group["archived_at"]:
        raise BusinessError("Skupina je archivovaná nebo neexistuje, upravit ji nelze.")
    testers = {user["id"]: user for user in list_users(db, active_only=True) if "tester" in user["roles"]}
    deputies = set(deputy_ids)
    if main_tester_id not in testers or not deputies <= set(testers) or main_tester_id in deputies:
        raise BusinessError("Hlavní tester nemůže být zároveň zástupcem a všichni musí mít aktivní účet s rolí Tester.")
    if not name.strip():
        raise BusinessError("Zadejte název skupiny.")
    db.execute(
        "UPDATE groups SET name = ?, main_tester_id = ?, double_control = ? WHERE id = ?",
        (name.strip(), main_tester_id, int(double_control), group_id),
    )
    db.execute("DELETE FROM group_deputies WHERE group_id = ?", (group_id,))
    for user_id in sorted(deputies):
        db.execute("INSERT INTO group_deputies (group_id, user_id) VALUES (?, ?)", (group_id, user_id))
    if double_control:
        scopes = db.execute(
            """
            SELECT vs.id FROM version_scenarios vs
            JOIN scenarios s ON s.id = vs.scenario_id
            JOIN versions v ON v.id = vs.version_id
            WHERE s.group_id = ? AND v.status = 'open'
            """,
            (group_id,),
        ).fetchall()
        for scope in scopes:
            db.execute("UPDATE version_scenarios SET double_control = 1 WHERE id = ?", (scope["id"],))
            ensure_assignments(db, scope["id"])


@transactional
def archive_group(db: sqlite3.Connection, group_id: int) -> None:
    db.execute("UPDATE groups SET archived_at = ? WHERE id = ? AND archived_at IS NULL", (iso_now(), group_id))


def get_scope(db: sqlite3.Connection, scope_id: int) -> dict[str, Any] | None:
    row = db.execute(
        """
        SELECT vs.*, s.name AS scenario_name, s.description, s.steps, s.expected_result,
               s.archived_at AS scenario_archived_at, s.group_id,
               g.name AS group_name, g.main_tester_id, g.archived_at AS group_archived_at,
               v.number AS version_number, v.kind AS version_kind, v.status AS version_status,
               v.created_at AS version_created_at, v.deadline, v.parent_version_id,
               pv.status AS parent_status
        FROM version_scenarios vs
        JOIN scenarios s ON s.id = vs.scenario_id
        JOIN groups g ON g.id = s.group_id
        JOIN versions v ON v.id = vs.version_id
        LEFT JOIN versions pv ON pv.id = v.parent_version_id
        WHERE vs.id = ?
        """,
        (scope_id,),
    ).fetchone()
    return _dict(row)


def version_is_locked(scope: dict[str, Any]) -> bool:
    return scope["version_status"] != "open" or scope["parent_status"] not in (None, "open")


def get_assignments(db: sqlite3.Connection, scope_id: int) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT a.*, u.display_name AS tester_name, u.username,
               r.result, r.note, r.helpdesk_url, r.is_blocker,
               r.created_at AS result_created_at, r.updated_at AS result_updated_at
        FROM test_assignments a
        LEFT JOIN users u ON u.id = a.tester_id
        LEFT JOIN test_results r ON r.assignment_id = a.id
        WHERE a.version_scenario_id = ?
        ORDER BY CASE a.slot WHEN 'primary' THEN 1 WHEN 'secondary' THEN 2 ELSE 3 END, a.id
        """,
        (scope_id,),
    ).fetchall()
    return [dict(row) for row in rows]


@transactional
def ensure_assignments(db: sqlite3.Connection, scope_id: int) -> None:
    scope = get_scope(db, scope_id)
    if not scope or not scope["double_control"]:
        return
    assignments = get_assignments(db, scope_id)
    single = next((item for item in assignments if item["slot"] == "single"), None)
    if single and not any(item["slot"] in {"primary", "secondary"} for item in assignments):
        slot = (
            "secondary"
            if single["tester_id"]
            and is_deputy(db, scope["group_id"], single["tester_id"])
            and single["tester_id"] != scope["main_tester_id"]
            else "primary"
        )
        db.execute("UPDATE test_assignments SET slot = ? WHERE id = ?", (slot, single["id"]))
        assignments = get_assignments(db, scope_id)
    slots = {item["slot"] for item in assignments}
    if "primary" not in slots:
        db.execute(
            "INSERT INTO test_assignments (version_scenario_id, slot, tester_id, created_at) VALUES (?, 'primary', ?, ?)",
            (scope_id, scope["main_tester_id"], iso_now()),
        )
    if "secondary" not in slots:
        db.execute(
            "INSERT INTO test_assignments (version_scenario_id, slot, tester_id, created_at) VALUES (?, 'secondary', NULL, ?)",
            (scope_id, iso_now()),
        )


@transactional
def create_scope(db: sqlite3.Connection, version_id: int, scenario_id: int) -> int:
    scenario = db.execute(
        """
        SELECT s.*, g.double_control, g.archived_at AS group_archived_at
        FROM scenarios s JOIN groups g ON g.id = s.group_id
        WHERE s.id = ?
        """,
        (scenario_id,),
    ).fetchone()
    if not scenario or scenario["archived_at"] or scenario["group_archived_at"]:
        raise BusinessError("Do verze lze přidat jen scénář, který není archivovaný a patří do aktivní skupiny.")
    existing = db.execute(
        "SELECT id FROM version_scenarios WHERE version_id = ? AND scenario_id = ?",
        (version_id, scenario_id),
    ).fetchone()
    if existing:
        return existing["id"]
    cursor = db.execute(
        "INSERT INTO version_scenarios (version_id, scenario_id, double_control, created_at) VALUES (?, ?, ?, ?)",
        (version_id, scenario_id, scenario["double_control"], iso_now()),
    )
    scope_id = cursor.lastrowid
    ensure_assignments(db, scope_id)
    return scope_id


@transactional
def create_version(
    db: sqlite3.Connection, number: str, kind: str, parent_version_id: int | None, scenario_ids: Iterable[int] = ()
) -> int:
    if not re.fullmatch(r"\d{3}", number):
        raise BusinessError("Číslo verze musí mít přesně tři číslice.")
    if db.execute("SELECT 1 FROM versions WHERE number = ?", (number,)).fetchone():
        raise BusinessError("Verze s tímto číslem už existuje. Zkontrolujte číslo od dodavatele.")
    if kind == "incremental":
        parent = db.execute("SELECT * FROM versions WHERE id = ?", (parent_version_id,)).fetchone()
        if not parent or parent["kind"] != "main":
            raise BusinessError("Přírůstková verze musí patřit k hlavní verzi.")
        if parent["status"] != "open":
            raise BusinessError("Přírůstkovou verzi lze založit pouze pro otevřenou hlavní verzi.")
    elif kind != "main":
        raise BusinessError("Neznámý typ verze.")
    created_at = utc_now()
    cursor = db.execute(
        """
        INSERT INTO versions (number, kind, parent_version_id, created_at, deadline)
        VALUES (?, ?, ?, ?, ?)
        """,
        (number, kind, parent_version_id, created_at.isoformat(timespec="seconds"), iso_deadline(created_at)),
    )
    version_id = cursor.lastrowid
    if kind == "main":
        selected = [
            row[0]
            for row in db.execute(
                """
                SELECT s.id FROM scenarios s
                JOIN groups g ON g.id = s.group_id
                WHERE s.archived_at IS NULL AND g.archived_at IS NULL
                ORDER BY s.id
                """
            ).fetchall()
        ]
    else:
        selected = list(dict.fromkeys(scenario_ids))
        if not selected:
            raise BusinessError("Přírůstková verze musí obsahovat alespoň jeden scénář. Vyberte, co se má testovat.")
    for scenario_id in selected:
        create_scope(db, version_id, scenario_id)
    return version_id


@transactional
def create_scenario(
    db: sqlite3.Connection,
    actor: dict[str, Any],
    group_id: int,
    name: str,
    description: str,
    steps: str,
    expected_result: str,
) -> int:
    group = get_group(db, group_id)
    if not group or group["archived_at"]:
        raise BusinessError("Skupina je archivovaná nebo neexistuje. Vyberte jinou.")
    if "admin" not in actor["roles"] and not is_group_member(db, group_id, actor["id"]):
        raise BusinessError("Scénář můžete přidat jen do skupiny, ve které testujete.")
    if not name.strip() or not steps.strip() or not expected_result.strip():
        raise BusinessError("Vyplňte název, kroky a očekávaný výsledek.")
    try:
        cursor = db.execute(
            """
            INSERT INTO scenarios (group_id, name, description, steps, expected_result, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                group_id,
                name.strip(),
                description.strip(),
                steps.strip(),
                expected_result.strip(),
                actor["id"],
                iso_now(),
            ),
        )
    except sqlite3.IntegrityError as error:
        raise BusinessError("Scénář s tímto názvem už ve skupině je. Zvolte jiný název.") from error
    scenario_id = cursor.lastrowid
    open_main_versions = db.execute(
        "SELECT id FROM versions WHERE kind = 'main' AND status = 'open' ORDER BY id"
    ).fetchall()
    for version in open_main_versions:
        create_scope(db, version["id"], scenario_id)
    return scenario_id


@transactional
def archive_scenario(db: sqlite3.Connection, scenario_id: int) -> None:
    db.execute("UPDATE scenarios SET archived_at = ? WHERE id = ? AND archived_at IS NULL", (iso_now(), scenario_id))


def get_scope_state(db: sqlite3.Connection, scope_id: int) -> dict[str, Any]:
    scope = get_scope(db, scope_id)
    if not scope:
        raise BusinessError("Scénář ve verzi neexistuje.")
    assignments = get_assignments(db, scope_id)
    resolutions = [
        dict(row)
        for row in db.execute(
            """
            SELECT rr.*, u.display_name AS decider_name
            FROM result_resolutions rr JOIN users u ON u.id = rr.decided_by
            WHERE rr.version_scenario_id = ? ORDER BY rr.decided_at, rr.id
            """,
            (scope_id,),
        ).fetchall()
    ]
    resolution = next((item for item in resolutions if item["active"]), None)
    by_slot = {item["slot"]: item for item in assignments}
    primary = by_slot.get("primary")
    secondary = by_slot.get("secondary")
    single = by_slot.get("single")
    both = bool(scope["double_control"] and primary and secondary and primary["result"] and secondary["result"])
    status = "pending"
    completed = False
    blocker = False
    final_note = ""
    waiting_slots: list[str] = []
    if scope["double_control"]:
        if not both:
            if not primary or not primary["result"]:
                waiting_slots.append("primary")
            if not secondary or not secondary["result"]:
                waiting_slots.append("secondary")
        elif resolution:
            status = resolution["final_result"]
            completed = True
            blocker = bool(resolution["final_is_blocker"])
            final_note = resolution["final_note"]
        elif primary["result"] == secondary["result"]:
            status = primary["result"]
            completed = True
            blocker = bool(primary["is_blocker"] or secondary["is_blocker"])
            final_note = primary["note"]
        else:
            status = "conflict"
    elif single and single["result"]:
        status = single["result"]
        completed = True
        blocker = bool(single["is_blocker"])
        final_note = single["note"]
    if scope["blocker_override"] is not None:
        blocker = bool(scope["blocker_override"])
    deadline = datetime.fromisoformat(scope["deadline"])
    overdue = not completed and utc_now() > deadline and not version_is_locked(scope)
    return {
        "scope": scope,
        "assignments": assignments,
        "resolutions": resolutions,
        "resolution": resolution,
        "status": status,
        "status_label": RESULT_LABELS[status],
        "completed": completed,
        "blocker": blocker,
        "final_note": final_note,
        "both": both,
        "waiting_slots": waiting_slots,
        "overdue": overdue,
        "locked": version_is_locked(scope),
    }


def list_scope_states(db: sqlite3.Connection, version_id: int) -> list[dict[str, Any]]:
    ids = db.execute(
        """
        SELECT vs.id FROM version_scenarios vs
        JOIN scenarios s ON s.id = vs.scenario_id
        JOIN groups g ON g.id = s.group_id
        WHERE vs.version_id = ?
        ORDER BY g.name COLLATE NOCASE, s.name COLLATE NOCASE, vs.id
        """,
        (version_id,),
    ).fetchall()
    return [get_scope_state(db, row[0]) for row in ids]


def get_version(db: sqlite3.Connection, version_id: int) -> dict[str, Any] | None:
    return _dict(db.execute("SELECT * FROM versions WHERE id = ?", (version_id,)).fetchone())


def get_family(db: sqlite3.Connection, version_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    version = get_version(db, version_id)
    if not version:
        raise BusinessError("Verze neexistuje.")
    main = get_version(db, version["parent_version_id"]) if version["kind"] == "incremental" else version
    incrementals = [
        dict(row)
        for row in db.execute(
            "SELECT * FROM versions WHERE parent_version_id = ? ORDER BY created_at, id",
            (main["id"],),
        ).fetchall()
    ]
    return main, [main, *incrementals]


def current_main_version(db: sqlite3.Connection) -> dict[str, Any] | None:
    return _dict(db.execute("SELECT * FROM versions WHERE kind = 'main' ORDER BY id DESC LIMIT 1").fetchone())


def blocker_scenario_ids(db: sqlite3.Connection, main_version_id: int) -> set[int]:
    result: set[int] = set()
    for state in list_scope_states(db, main_version_id):
        if state["completed"] and state["blocker"]:
            result.add(state["scope"]["scenario_id"])
    return result


def _slot_available(
    db: sqlite3.Connection, scope: dict[str, Any], assignment: dict[str, Any], user: dict[str, Any]
) -> bool:
    if assignment["result"]:
        return False
    if assignment["ad_hoc"]:
        return assignment["tester_id"] == user["id"]
    if assignment["slot"] == "primary":
        return scope["main_tester_id"] == user["id"]
    if assignment["slot"] == "secondary":
        return is_deputy(db, scope["group_id"], user["id"])
    return is_group_member(db, scope["group_id"], user["id"])


def available_slot(db: sqlite3.Connection, state: dict[str, Any], user: dict[str, Any]) -> str | None:
    if "tester" not in user["roles"] or state["locked"]:
        return None
    if any(item["tester_id"] == user["id"] and item["result"] for item in state["assignments"]):
        return None
    scope = state["scope"]
    if not scope["double_control"]:
        return "single" if is_group_member(db, scope["group_id"], user["id"]) else None
    for assignment in state["assignments"]:
        if _slot_available(db, scope, assignment, user):
            return assignment["slot"]
    return None


def can_view_scope(db: sqlite3.Connection, state: dict[str, Any], user: dict[str, Any]) -> bool:
    if "admin" in user["roles"]:
        return True
    if "viewer" in user["roles"] and "tester" not in user["roles"]:
        return False
    if user["can_change_results"] and ({"admin", "tester"} & set(user["roles"])):
        return True
    if is_group_member(db, state["scope"]["group_id"], user["id"]):
        return True
    return any(item["tester_id"] == user["id"] for item in state["assignments"])


def visible_assignments(state: dict[str, Any], user: dict[str, Any]) -> list[dict[str, Any]]:
    assignments = [item for item in state["assignments"] if item["result"]]
    if state["scope"]["double_control"] and not state["both"]:
        return [item for item in assignments if item["tester_id"] == user["id"]]
    return assignments


def decider_id(db: sqlite3.Connection, state: dict[str, Any]) -> int | None:
    scope = state["scope"]
    by_slot = {item["slot"]: item for item in state["assignments"]}
    primary = by_slot.get("primary")
    secondary = by_slot.get("secondary")
    if not primary or not secondary:
        return None
    if not primary["ad_hoc"]:
        return scope["main_tester_id"]
    if secondary["tester_id"] and not secondary["ad_hoc"] and is_deputy(db, scope["group_id"], secondary["tester_id"]):
        return secondary["tester_id"]
    row = db.execute(
        "SELECT user_id FROM group_deputies WHERE group_id = ? ORDER BY user_id LIMIT 1",
        (scope["group_id"],),
    ).fetchone()
    return row[0] if row else None


def _validate_result(result: str, note: str, helpdesk_url: str, is_blocker: bool) -> tuple[str, str, int]:
    if result not in RESULTS:
        raise BusinessError("Vyberte výsledek testu.")
    if len(note) > 10000:
        raise BusinessError("Poznámka je příliš dlouhá. Zkraťte ji na 10 000 znaků.")
    helpdesk_url = helpdesk_url.strip()
    if result == "failed":
        parsed = urlparse(helpdesk_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise BusinessError(
                "U neúspěšného testu chybí platný odkaz na požadavek v helpdesku. Vložte celou adresu včetně https://."
            )
        if len(helpdesk_url) > 2000:
            raise BusinessError("Odkaz do helpdesku je příliš dlouhý. Vložte adresu do 2 000 znaků.")
    else:
        helpdesk_url = ""
        is_blocker = False
    return note.strip(), helpdesk_url, int(is_blocker and result == "failed")


@transactional
def submit_result(
    db: sqlite3.Connection,
    scope_id: int,
    user: dict[str, Any],
    result: str,
    note: str,
    helpdesk_url: str,
    is_blocker: bool,
    slot: str | None = None,
    assignment_id: int | None = None,
) -> int:
    state = get_scope_state(db, scope_id)
    scope = state["scope"]
    if state["locked"]:
        raise BusinessError("Verze je uzamčená, výsledky už nelze měnit.")
    note, helpdesk_url, blocker = _validate_result(result, note, helpdesk_url, is_blocker)
    now = iso_now()
    if assignment_id is not None:
        assignment = next(
            (item for item in state["assignments"] if item["id"] == assignment_id and item["result"]), None
        )
        if not assignment:
            raise BusinessError("Tento výsledek ještě nebyl potvrzen, není co měnit.")
        if not user["can_change_results"] or not ({"admin", "tester"} & set(user["roles"])):
            raise BusinessError("Nemáte oprávnění měnit potvrzené výsledky. Přidělit ho může administrátor.")
        if scope["double_control"] and not state["both"] and assignment["tester_id"] != user["id"]:
            raise BusinessError("Výsledek druhého testera zůstává skrytý, dokud test nepotvrdíte oba.")
        db.execute(
            """
            INSERT INTO result_history
                (assignment_id, changed_by, changed_at, old_result, new_result, old_note, new_note,
                 old_helpdesk_url, new_helpdesk_url, old_is_blocker, new_is_blocker)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assignment_id,
                user["id"],
                now,
                assignment["result"],
                result,
                assignment["note"],
                note,
                assignment["helpdesk_url"],
                helpdesk_url,
                assignment["is_blocker"],
                blocker,
            ),
        )
        db.execute(
            """
            UPDATE test_results
            SET result = ?, note = ?, helpdesk_url = ?, is_blocker = ?, updated_at = ?
            WHERE assignment_id = ?
            """,
            (result, note, helpdesk_url, blocker, now, assignment_id),
        )
        db.execute("UPDATE result_resolutions SET active = 0 WHERE version_scenario_id = ? AND active = 1", (scope_id,))
        return assignment_id
    if "tester" not in user["roles"]:
        raise BusinessError("Výsledek může potvrdit jen uživatel s rolí Tester.")
    selected_slot = slot or available_slot(db, state, user)
    if not selected_slot:
        raise BusinessError("Tento test na vás nečeká. Buď už je hotový, nebo ho má provést někdo jiný.")
    if scope["double_control"]:
        assignment = next((item for item in state["assignments"] if item["slot"] == selected_slot), None)
        if not assignment or not _slot_available(db, scope, assignment, user):
            raise BusinessError("Tuto část dvojí slepé kontroly má provést někdo jiný.")
        assignment_id = assignment["id"]
        db.execute("UPDATE test_assignments SET tester_id = ? WHERE id = ?", (user["id"], assignment_id))
    else:
        if not is_group_member(db, scope["group_id"], user["id"]):
            raise BusinessError("V této skupině netestujete. Přidat vás může administrátor.")
        assignment = next((item for item in state["assignments"] if item["slot"] == "single"), None)
        if assignment and assignment["result"]:
            raise BusinessError("Výsledek už mezitím potvrdil někdo jiný.")
        if assignment:
            assignment_id = assignment["id"]
            db.execute("UPDATE test_assignments SET tester_id = ? WHERE id = ?", (user["id"], assignment_id))
        else:
            cursor = db.execute(
                "INSERT INTO test_assignments (version_scenario_id, slot, tester_id, created_at) VALUES (?, 'single', ?, ?)",
                (scope_id, user["id"], now),
            )
            assignment_id = cursor.lastrowid
    db.execute(
        """
        INSERT INTO test_results
            (assignment_id, result, note, helpdesk_url, is_blocker, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (assignment_id, result, note, helpdesk_url, blocker, now, now),
    )
    return assignment_id


def prepare_attachments(files: Iterable[Any], max_bytes: int) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    for upload in files:
        if not getattr(upload, "filename", None):
            continue
        if len(prepared) >= 5:
            raise BusinessError("Vybrali jste víc než 5 snímků. Vyberte jich nejvýše 5.")
        content_type = (upload.content_type or "").lower()
        if content_type not in ALLOWED_ATTACHMENT_TYPES:
            raise BusinessError("Přiložit lze jen obrázky PNG, JPEG, WebP nebo GIF.")
        content = upload.file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise BusinessError(
                f"Snímek {upload.filename} je větší než {file_size(max_bytes)}. Zmenšete ho nebo vyberte jiný."
            )
        prepared.append(
            {
                "original_name": Path(upload.filename).name[:255],
                "content_type": content_type,
                "content": content,
            }
        )
    return prepared


@transactional
def store_attachments(db: sqlite3.Connection, assignment_id: int, directory: Path, files: list[dict[str, Any]]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for item in files:
        stored_name = uuid4().hex + ALLOWED_ATTACHMENT_TYPES[item["content_type"]]
        (directory / stored_name).write_bytes(item["content"])
        db.execute(
            """
            INSERT INTO attachments
                (assignment_id, original_name, stored_name, content_type, size_bytes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                assignment_id,
                item["original_name"],
                stored_name,
                item["content_type"],
                len(item["content"]),
                iso_now(),
            ),
        )


def list_attachments(db: sqlite3.Connection, assignment_ids: Iterable[int]) -> list[dict[str, Any]]:
    ids = list(assignment_ids)
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    return [
        dict(row)
        for row in db.execute(
            f"SELECT * FROM attachments WHERE assignment_id IN ({placeholders}) ORDER BY id", ids
        ).fetchall()
    ]


@transactional
def activate_double_control(db: sqlite3.Connection, scope_id: int) -> None:
    state = get_scope_state(db, scope_id)
    if state["locked"]:
        raise BusinessError("Verze je uzamčená, měnit ji už nelze.")
    db.execute("UPDATE version_scenarios SET double_control = 1 WHERE id = ?", (scope_id,))
    ensure_assignments(db, scope_id)


@transactional
def delegate_tester(db: sqlite3.Connection, scope_id: int, slot: str, user_id: int) -> None:
    state = get_scope_state(db, scope_id)
    if state["locked"] or not state["scope"]["double_control"] or slot not in {"primary", "secondary"}:
        raise BusinessError("Test lze předat jen u dvojí slepé kontroly v otevřené verzi.")
    assignee = get_user(db, user_id)
    if not assignee or not assignee["is_active"] or "tester" not in assignee["roles"]:
        raise BusinessError("Test lze předat jen uživateli s aktivním účtem a rolí Tester.")
    assignment = next((item for item in state["assignments"] if item["slot"] == slot), None)
    if not assignment or assignment["result"]:
        raise BusinessError("Tento test už má potvrzený výsledek, předat ho nelze.")
    db.execute(
        "UPDATE test_assignments SET tester_id = ?, ad_hoc = 1 WHERE id = ?",
        (user_id, assignment["id"]),
    )


@transactional
def set_blocker_override(db: sqlite3.Connection, scope_id: int, actor: dict[str, Any], value: int | None) -> None:
    state = get_scope_state(db, scope_id)
    if state["locked"]:
        raise BusinessError("Verze je uzamčená, měnit ji už nelze.")
    if value not in (None, 0, 1):
        raise BusinessError("Vyberte, zda jde o blokr.")
    old_value = state["scope"]["blocker_override"]
    now = iso_now()
    db.execute(
        """
        UPDATE version_scenarios
        SET blocker_override = ?, blocker_overridden_by = ?, blocker_overridden_at = ?
        WHERE id = ?
        """,
        (value, actor["id"] if value is not None else None, now if value is not None else None, scope_id),
    )
    db.execute(
        """
        INSERT INTO blocker_override_history
            (version_scenario_id, old_value, new_value, changed_by, changed_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (scope_id, old_value, value, actor["id"], now),
    )


@transactional
def resolve_conflict(
    db: sqlite3.Connection,
    scope_id: int,
    user: dict[str, Any],
    final_result: str,
    final_note: str,
    final_is_blocker: bool,
) -> None:
    state = get_scope_state(db, scope_id)
    if state["locked"] or state["status"] != "conflict":
        raise BusinessError("Není co rozhodnout. Rozpor už je vyřešený nebo je verze uzamčená.")
    if decider_id(db, state) != user["id"]:
        raise BusinessError("Rozpor může rozhodnout pouze určený hlavní tester nebo oficiální zástupce.")
    by_slot = {item["slot"]: item for item in state["assignments"]}
    allowed = {by_slot["primary"]["result"], by_slot["secondary"]["result"]}
    if final_result not in allowed:
        raise BusinessError("Vyberte jeden ze dvou potvrzených výsledků.")
    if final_result != "failed":
        final_is_blocker = False
    if len(final_note) > 10000:
        raise BusinessError("Poznámka k rozhodnutí je příliš dlouhá. Zkraťte ji na 10 000 znaků.")
    db.execute(
        """
        INSERT INTO result_resolutions
            (version_scenario_id, decided_by, decided_at, final_result, final_note, final_is_blocker,
             primary_result, secondary_result)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scope_id,
            user["id"],
            iso_now(),
            final_result,
            final_note.strip(),
            int(final_is_blocker),
            by_slot["primary"]["result"],
            by_slot["secondary"]["result"],
        ),
    )


@transactional
def remove_scope(db: sqlite3.Connection, scope_id: int) -> None:
    state = get_scope_state(db, scope_id)
    if state["locked"]:
        raise BusinessError("Verze je uzamčená, měnit ji už nelze.")
    if any(item["result"] for item in state["assignments"]):
        raise BusinessError(
            "Scénář už má potvrzený výsledek, z verze ho odebrat nelze. Pro příští verze ho archivujte ve Správě."
        )
    db.execute("DELETE FROM version_scenarios WHERE id = ?", (scope_id,))


@transactional
def set_version_status(
    db: sqlite3.Connection, version_id: int, status: str, approver_name: str = "", approval_date: str = ""
) -> None:
    version = get_version(db, version_id)
    if not version or version["status"] != "open":
        raise BusinessError("Verze už je uzavřená, její stav nelze změnit.")
    if status not in {"deployed", "rejected", "withdrawn"}:
        raise BusinessError("Vyberte nový stav verze.")
    if status == "deployed":
        if not approver_name.strip():
            raise BusinessError("Zadejte jméno schvalovatele.")
        try:
            datetime.strptime(approval_date, "%Y-%m-%d")
        except ValueError as error:
            raise BusinessError("Zadejte platné datum schválení.") from error
    db.execute(
        """
        UPDATE versions
        SET status = ?, approver_name = ?, approval_date = ?, deployed_at = ?
        WHERE id = ?
        """,
        (
            status,
            approver_name.strip() if status == "deployed" else None,
            approval_date if status == "deployed" else None,
            iso_now() if status == "deployed" else None,
            version_id,
        ),
    )
