import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    secret_key: str
    database_path: Path
    attachment_dir: Path
    admin_username: str
    admin_password: str | None
    admin_display_name: str
    secure_cookies: bool
    session_hours: int
    max_upload_bytes: int

    @classmethod
    def from_env(cls) -> "Settings":
        secret_key = os.getenv("RM_SECRET_KEY", "")
        if len(secret_key) < 32:
            raise RuntimeError("RM_SECRET_KEY must contain at least 32 characters")
        return cls(
            secret_key=secret_key,
            database_path=Path(os.getenv("RM_DATABASE_PATH", "data/rm.db")),
            attachment_dir=Path(os.getenv("RM_ATTACHMENT_DIR", "data/attachments")),
            admin_username=os.getenv("RM_ADMIN_USERNAME", "admin"),
            admin_password=os.getenv("RM_ADMIN_PASSWORD"),
            admin_display_name=os.getenv("RM_ADMIN_DISPLAY_NAME", "Administrátor"),
            secure_cookies=_env_bool("RM_SECURE_COOKIES"),
            session_hours=int(os.getenv("RM_SESSION_HOURS", "8")),
            max_upload_bytes=int(os.getenv("RM_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
        )
