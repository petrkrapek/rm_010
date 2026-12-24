import secrets

from pwdlib import PasswordHash

from .errors import BusinessError

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise BusinessError("Heslo je příliš krátké. Zadejte nejméně 12 znaků.")
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return password_hash.verify(password, hashed)
    except ValueError:
        return False


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)
