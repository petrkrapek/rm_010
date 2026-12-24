"""Souhrn hlavní verze a jejích přírůstkových verzí pro obrazovku Přehled."""

from typing import Any

from .wording import counted, status_count

CLOSED_HEADLINES = {
    "deployed": "Verze je nasazená",
    "rejected": "Verze je zamítnutá",
    "withdrawn": "Verze je stažená",
}
VOID_STATUSES = {"rejected", "withdrawn"}
STATUS_ORDER = ("success", "failed", "untestable", "conflict", "pending")


def _blockers(versions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Vrátí nevyřešené blokry (poslední výskyt scénáře) a počet úspěšně přetestovaných.

    Blokr uzavře jen pozdější úspěšný test téhož scénáře bez blokru. Zamítnuté a stažené verze se nepočítají.
    """
    unresolved: dict[int, dict[str, Any]] = {}
    retested = 0
    for item in versions:
        if item["version"]["status"] in VOID_STATUSES:
            continue
        for state in item["states"]:
            if not state["completed"]:
                continue
            scenario_id = state["scope"]["scenario_id"]
            if state["blocker"]:
                unresolved[scenario_id] = state
            elif state["status"] == "success" and unresolved.pop(scenario_id, None):
                retested += 1
    return list(unresolved.values()), retested


def _matrix(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Skupiny → scénáře → buňka pro každou verzi (None, pokud scénář ve verzi není)."""
    groups: dict[str, dict[int, dict[str, Any]]] = {}
    for column, item in enumerate(versions):
        for state in item["states"]:
            scope = state["scope"]
            row = groups.setdefault(scope["group_name"], {}).setdefault(
                scope["scenario_id"],
                {
                    "name": scope["scenario_name"],
                    "archived": bool(scope["scenario_archived_at"]),
                    "double_control": False,
                    "cells": [None] * len(versions),
                },
            )
            row["cells"][column] = state
            row["double_control"] = row["double_control"] or bool(scope["double_control"])
    result = []
    for name in sorted(groups, key=str.casefold):
        rows = sorted(groups[name].values(), key=lambda row: row["name"].casefold())
        states = [cell for row in rows for cell in row["cells"] if cell]
        parts = []
        for status in STATUS_ORDER:
            amount = sum(state["status"] == status for state in states)
            if amount:
                parts.append(status_count(status, amount))
        overdue = sum(state["overdue"] for state in states)
        if overdue:
            parts.append(f"{overdue} po termínu")
        result.append({"name": name, "rows": rows, "counts": ", ".join(parts)})
    return result


def build_overview(main: dict[str, Any], versions: list[dict[str, Any]]) -> dict[str, Any]:
    counted_states = [
        state for item in versions if item["version"]["status"] not in VOID_STATUSES for state in item["states"]
    ]
    remaining = [state for state in counted_states if not state["completed"] and not state["locked"]]
    conflicts = sum(state["status"] == "conflict" for state in remaining)
    overdue = sum(state["overdue"] for state in remaining)
    blockers, retested = _blockers(versions)

    if main["status"] in CLOSED_HEADLINES:
        tone = "done" if main["status"] == "deployed" else "closed"
        headline = CLOSED_HEADLINES[main["status"]]
    elif not counted_states:
        tone, headline = "progress", "Verze zatím nemá žádné scénáře"
    elif blockers:
        tone, headline = "blocked", f"Nasazení brání {counted(len(blockers), 'blokr', 'blokry', 'blokrů')}"
    elif remaining:
        tone = "attention" if conflicts or overdue else "progress"
        headline = f"Zbývá dokončit {counted(len(remaining), 'test', 'testy', 'testů')}"
    else:
        tone, headline = "done", "Všechny testy jsou hotové a bez blokru"

    facts = []
    if counted_states and main["status"] not in VOID_STATUSES:
        done = sum(state["completed"] for state in counted_states)
        facts.append(f"Hotovo {done} z {counted(len(counted_states), 'testu', 'testů', 'testů')}.")
    details = []
    if conflicts:
        details.append(counted(conflicts, "rozpor k rozhodnutí", "rozpory k rozhodnutí", "rozporů k rozhodnutí"))
    if overdue:
        details.append(counted(overdue, "test po termínu", "testy po termínu", "testů po termínu"))
    minor = sum(state["status"] == "failed" and state["completed"] and not state["blocker"] for state in counted_states)
    if minor:
        details.append(
            counted(
                minor,
                "neúspěšný výsledek bez blokru",
                "neúspěšné výsledky bez blokru",
                "neúspěšných výsledků bez blokru",
            )
        )
    untestable = sum(state["status"] == "untestable" for state in counted_states)
    if untestable:
        details.append(f"{counted(untestable, 'test', 'testy', 'testů')} nešlo provést")
    if retested:
        details.append(
            counted(
                retested,
                "blokr už úspěšně přetestovaný",
                "blokry už úspěšně přetestované",
                "blokrů už úspěšně přetestovaných",
            )
        )
    if details and main["status"] not in VOID_STATUSES:
        facts.append(f"{', '.join(details)}.")
    return {
        "tone": tone,
        "headline": headline,
        "facts": " ".join(facts),
        "blockers": [] if main["status"] in CLOSED_HEADLINES else blockers,
        "groups": _matrix(versions),
    }
