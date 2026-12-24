import os
import re
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_import_directory = tempfile.TemporaryDirectory()
os.environ["RM_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters"
os.environ["RM_ADMIN_PASSWORD"] = "initial-password"
os.environ["RM_DATABASE_PATH"] = str(Path(_import_directory.name) / "import.db")
os.environ["RM_ATTACHMENT_DIR"] = str(Path(_import_directory.name) / "attachments")

from app.config import Settings
from app.main import create_app
from app.services import create_group, create_scenario, create_user, create_version, get_user

ADMIN_PASSWORD = "initial-password"
MAIN_PASSWORD = "main-password-123"
DEPUTY_PASSWORD = "deputy-password-123"
VIEWER_PASSWORD = "viewer-password-123"


def csrf_from(response) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text[:1000]
    return match.group(1)


def login(client: TestClient, username: str, password: str):
    response = client.get("/login")
    token = csrf_from(response)
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": token, "next": "/dashboard"},
        follow_redirects=False,
    )


def post(client: TestClient, path: str, data: dict | None = None, files: dict | None = None, follow: bool = True):
    page = client.get("/dashboard", follow_redirects=True)
    token = csrf_from(page)
    payload = dict(data or {})
    payload["csrf_token"] = token
    return client.post(path, data=payload, files=files, follow_redirects=follow)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        secret_key="test-secret-key-with-at-least-32-characters",
        database_path=tmp_path / "rm.db",
        attachment_dir=tmp_path / "attachments",
        admin_username="admin",
        admin_password=ADMIN_PASSWORD,
        admin_display_name="Hlavní administrátor",
        secure_cookies=False,
        session_hours=8,
        max_upload_bytes=1024 * 1024,
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def clients(app):
    instances = []

    def factory() -> TestClient:
        client = TestClient(app)
        client.__enter__()
        instances.append(client)
        return client

    yield factory
    for client in instances:
        client.__exit__(None, None, None)


@pytest.fixture
def db(app):
    connection = app.state.database.connect()
    yield connection
    connection.close()


@pytest.fixture
def basic(db):
    with db:
        admin = get_user(db, 1)
        db.execute("UPDATE users SET must_change_password = 0 WHERE id = 1")
        main_id = create_user(db, "main.tester", "Hlavní Tester", MAIN_PASSWORD, ["tester"])
        deputy_id = create_user(db, "deputy.tester", "Zástupce Tester", DEPUTY_PASSWORD, ["tester"])
        viewer_id = create_user(db, "viewer", "Dohled Overovac", VIEWER_PASSWORD, ["viewer"])
        db.execute("UPDATE users SET must_change_password = 0 WHERE id IN (?, ?, ?)", (main_id, deputy_id, viewer_id))
        group_id = create_group(db, "Jádro", main_id, [deputy_id])
        scenario_id = create_scenario(
            db,
            admin,
            group_id,
            "Přihlášení uživatele",
            "Základní scénář přihlášení",
            "1. Otevřít aplikaci\n2. Zadat údaje\n3. Přihlásit",
            "Uživatel je přihlášen",
        )
        version_id = create_version(db, "678", "main", None)
    return {
        "admin_id": 1,
        "main_id": main_id,
        "deputy_id": deputy_id,
        "viewer_id": viewer_id,
        "group_id": group_id,
        "scenario_id": scenario_id,
        "version_id": version_id,
    }
