"""Česká slova závislá na počtu a hlášky sdílené mezi obrazovkami."""

from .errors import BusinessError

INVALID_INPUT = "Formulář obsahuje neplatnou hodnotu. Zkontrolujte vyplněná pole a odešlete ho znovu."
STATUS_FORMS = {
    "success": ("úspěšný", "úspěšné", "úspěšných"),
    "failed": ("neúspěšný", "neúspěšné", "neúspěšných"),
    "untestable": ("nelze otestovat", "nelze otestovat", "nelze otestovat"),
    "conflict": ("rozpor", "rozpory", "rozporů"),
    "pending": ("neprovedený", "neprovedené", "neprovedených"),
}


def counted(amount: int, one: str, few: str, many: str) -> str:
    """1 test, 2 testy, 5 testů."""
    word = one if amount == 1 else few if 2 <= amount <= 4 else many
    return f"{amount} {word}"


def status_count(status: str, amount: int) -> str:
    return counted(amount, *STATUS_FORMS[status])


def error_text(error: Exception) -> str:
    """Uživateli se ukazují jen texty psané pro něj, nikdy interní text výjimky."""
    return str(error) if isinstance(error, BusinessError) else INVALID_INPUT


def file_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{round(size / 1024)} kB"
    return f"{size / (1024 * 1024):.1f}".rstrip("0").rstrip(".").replace(".", ",") + " MB"
