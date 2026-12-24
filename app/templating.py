from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .security import new_csrf_token
from .services import RESULT_LABELS, ROLE_LABELS, SLOT_LABELS, VERSION_STATUS_LABELS
from .wording import counted, file_size

templates = Jinja2Templates(directory=str(Path(__file__).with_name("templates")))


def format_datetime(value: str | None) -> str:
    if not value:
        return "—"
    return datetime.fromisoformat(value).strftime("%d. %m. %Y %H:%M") + " UTC"


def format_date(value: str | None) -> str:
    if not value:
        return "—"
    return datetime.strptime(value, "%Y-%m-%d").strftime("%d. %m. %Y")


templates.env.filters["datetime"] = format_datetime
templates.env.filters["date"] = format_date
templates.env.filters["filesize"] = file_size
templates.env.globals.update(
    RESULT_LABELS=RESULT_LABELS,
    ROLE_LABELS=ROLE_LABELS,
    SLOT_LABELS=SLOT_LABELS,
    VERSION_STATUS_LABELS=VERSION_STATUS_LABELS,
    counted=counted,
)


def flash(request: Request, message: str, category: str = "success") -> None:
    messages = request.session.get("flash", [])
    messages.append({"message": message, "category": category})
    request.session["flash"] = messages


def render(request: Request, name: str, user: dict[str, Any] | None = None, status_code: int = 200, **context: Any):
    csrf_token = request.session.get("csrf_token")
    if not csrf_token:
        csrf_token = new_csrf_token()
        request.session["csrf_token"] = csrf_token
    flashes = request.session.pop("flash", [])
    return templates.TemplateResponse(
        request=request,
        name=name,
        status_code=status_code,
        context={
            "user": user,
            "csrf_token": csrf_token,
            "flashes": flashes,
            **context,
        },
    )
