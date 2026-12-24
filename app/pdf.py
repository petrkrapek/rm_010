import sqlite3
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .db import iso_now
from .services import RESULT_LABELS, SLOT_LABELS, VERSION_STATUS_LABELS, get_family, list_scope_states
from .templating import format_date, format_datetime

# Stejné hodnoty jako tokeny --ink, --muted, --line a --paper v app/static/app.css.
INK = colors.HexColor("#14262b")
MUTED = colors.HexColor("#4b5e65")
LINE = colors.HexColor("#c6d1d3")
PAPER = colors.HexColor("#edf1f1")


def _fonts() -> tuple[str, str]:
    font_directory = Path(__file__).with_name("fonts")
    regular = font_directory / "DejaVuSans.ttf"
    bold = font_directory / "DejaVuSans-Bold.ttf"
    if not regular.is_file() or not bold.is_file():
        raise RuntimeError("Packaged DejaVu fonts are missing")
    pdfmetrics.registerFont(TTFont("RM Sans", str(regular)))
    pdfmetrics.registerFont(TTFont("RM Sans Bold", str(bold)))
    pdfmetrics.registerFontFamily("RM Sans", normal="RM Sans", bold="RM Sans Bold")
    return "RM Sans", "RM Sans Bold"


def build_report(db: sqlite3.Connection, main_version_id: int) -> bytes:
    main, family = get_family(db, main_version_id)
    regular, bold = _fonts()
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "RMTitle",
        parent=styles["Title"],
        fontName=bold,
        fontSize=20,
        leading=25,
        alignment=TA_LEFT,
        textColor=INK,
    )
    heading = ParagraphStyle(
        "RMHeading",
        parent=styles["Heading1"],
        fontName=bold,
        fontSize=14,
        leading=18,
        textColor=INK,
        spaceBefore=8,
        spaceAfter=8,
    )
    subheading = ParagraphStyle(
        "RMSubheading",
        parent=styles["Heading2"],
        fontName=bold,
        fontSize=10,
        leading=13,
        textColor=INK,
        spaceBefore=8,
        spaceAfter=4,
    )
    body = ParagraphStyle("RMBody", parent=styles["BodyText"], fontName=regular, fontSize=8.5, leading=12, spaceAfter=5)
    small = ParagraphStyle("RMSmall", parent=body, fontSize=7.2, leading=9.5)
    cell = ParagraphStyle("RMCell", parent=body, fontSize=7.2, leading=9, spaceAfter=0)
    cell_bold = ParagraphStyle("RMCellBold", parent=cell, fontName=bold)

    def text(value: object, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(str(value if value is not None else "—")).replace("\n", "<br/>"), style)

    def table(rows: list[list[object]], widths: list[float]) -> Table:
        converted = [
            [item if isinstance(item, Paragraph) else text(item, cell_bold if row_index == 0 else cell) for item in row]
            for row_index, row in enumerate(rows)
        ]
        result = Table(converted, colWidths=widths, repeatRows=1, hAlign="LEFT")
        result.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), PAPER),
                    ("TEXTCOLOR", (0, 0), (-1, 0), INK),
                    ("GRID", (0, 0), (-1, -1), 0.35, LINE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return result

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"RM report verze {main['number']}",
        author="Release Manager",
    )
    version_data = [{"version": version, "states": list_scope_states(db, version["id"])} for version in family]
    story: list[object] = [
        text("Release Manager – report testování", title),
        text(f"NIS Chameleon · hlavní verze {main['number']}", subheading),
        text(f"Vygenerováno: {format_datetime(iso_now())}"),
        table(
            [
                ["Hlavní verze", "Stav", "Založena", "Termín testů"],
                [
                    main["number"],
                    VERSION_STATUS_LABELS[main["status"]],
                    format_datetime(main["created_at"]),
                    format_datetime(main["deadline"]),
                ],
            ],
            [28 * mm, 35 * mm, 55 * mm, 55 * mm],
        ),
        Spacer(1, 6 * mm),
        text("1. Rozsah testování", heading),
    ]
    scope_rows: list[list[object]] = [["Verze", "Typ", "Skupina", "Scénář", "Stav"]]
    for item in version_data:
        for state in item["states"]:
            scope_rows.append(
                [
                    item["version"]["number"],
                    "Přírůstková" if item["version"]["kind"] == "incremental" else "Hlavní",
                    state["scope"]["group_name"],
                    state["scope"]["scenario_name"]
                    + (" (archivovaný)" if state["scope"]["scenario_archived_at"] else ""),
                    state["status_label"] + (", po termínu" if state["overdue"] else ""),
                ]
            )
    story.append(table(scope_rows, [16 * mm, 25 * mm, 35 * mm, 65 * mm, 32 * mm]))
    story.extend([PageBreak(), text("2. Výsledky a poznámky k jednotlivým scénářům", heading)])
    for item in version_data:
        story.append(
            text(f"Verze {item['version']['number']} · {VERSION_STATUS_LABELS[item['version']['status']]}", subheading)
        )
        for state in item["states"]:
            scope = state["scope"]
            story.append(text(f"{scope['group_name']} / {scope['scenario_name']}", subheading))
            story.append(text(f"Popis: {scope['description'] or 'Bez popisu'}", small))
            story.append(text(f"Kroky: {scope['steps']}", small))
            story.append(text(f"Očekávaný výsledek: {scope['expected_result']}", small))
            story.append(
                text(
                    f"Stav: {state['status_label']} · Blokr: {'ano' if state['completed'] and state['blocker'] else 'ne' if state['completed'] else 'zatím neurčeno'} · termín: {format_datetime(scope['deadline'])}"
                )
            )
            if scope["double_control"] and not state["both"]:
                story.append(
                    text(
                        "Dvojí slepá kontrola čeká na druhé provedení. Dílčí výsledky, poznámky a časy prvního testera nejsou v reportu uvedeny.",
                        small,
                    )
                )
                continue
            performed = [assignment for assignment in state["assignments"] if assignment["result"]]
            if not performed:
                story.append(text("Test nebyl proveden.", small))
            for assignment in performed:
                story.append(
                    text(
                        f"{SLOT_LABELS[assignment['slot']]} · {assignment['tester_name'] or 'neznámý tester'} · {RESULT_LABELS[assignment['result']]} · provedeno {format_datetime(assignment['result_created_at'])}",
                        small,
                    )
                )
                story.append(text(f"Poznámka: {assignment['note'] or 'Bez poznámky'}", small))
                if assignment["helpdesk_url"]:
                    story.append(text(f"Helpdesk: {assignment['helpdesk_url']}", small))
                if assignment["is_blocker"]:
                    story.append(text("Tester označil chybu jako blokr.", small))
                history = db.execute(
                    """
                    SELECT h.*, u.display_name AS changed_by_name FROM result_history h
                    JOIN users u ON u.id = h.changed_by WHERE h.assignment_id = ? ORDER BY h.changed_at, h.id
                    """,
                    (assignment["id"],),
                ).fetchall()
                for change in history:
                    story.append(
                        text(
                            f"Změna {format_datetime(change['changed_at'])} · {change['changed_by_name']}: {RESULT_LABELS[change['old_result']]} → {RESULT_LABELS[change['new_result']]}; původní poznámka: {change['old_note'] or '—'}",
                            small,
                        )
                    )
            for resolution in state["resolutions"]:
                story.append(
                    text(
                        f"Rozpor rozhodl {resolution['decider_name']} dne {format_datetime(resolution['decided_at'])}: {RESULT_LABELS[resolution['primary_result']]} / {RESULT_LABELS[resolution['secondary_result']]} → {RESULT_LABELS[resolution['final_result']]}. Poznámka: {resolution['final_note'] or '—'} Blokr: {'ano' if resolution['final_is_blocker'] else 'ne'}. {'Platné rozhodnutí' if resolution['active'] else 'Zneplatněno pozdější změnou.'}",
                        small,
                    )
                )
    story.extend([PageBreak(), text("3. Neprovedené testy", heading)])
    pending_rows: list[list[object]] = [["Verze", "Skupina", "Scénář", "Termín", "Po termínu"]]
    for item in version_data:
        for state in item["states"]:
            if state["status"] == "pending":
                pending_rows.append(
                    [
                        item["version"]["number"],
                        state["scope"]["group_name"],
                        state["scope"]["scenario_name"],
                        format_datetime(state["scope"]["deadline"]),
                        "ano" if state["overdue"] else "ne",
                    ]
                )
    story.append(
        table(
            pending_rows if len(pending_rows) > 1 else [["Žádné neprovedené testy."]],
            [16 * mm, 35 * mm, 55 * mm, 40 * mm, 27 * mm] if len(pending_rows) > 1 else [173 * mm],
        )
    )
    story.extend([Spacer(1, 5 * mm), text("4. Rozpory dvojí kontroly a jejich rozhodnutí", heading)])
    conflict_found = False
    for item in version_data:
        for state in item["states"]:
            if state["status"] == "conflict" or state["resolutions"]:
                conflict_found = True
                story.append(
                    text(
                        f"Verze {item['version']['number']} · {state['scope']['group_name']} / {state['scope']['scenario_name']}: {state['status_label']}",
                        subheading,
                    )
                )
                if state["status"] == "conflict":
                    by_slot = {assignment["slot"]: assignment for assignment in state["assignments"]}
                    story.append(
                        text(
                            f"Nerozhodnuto: hlavní tester {RESULT_LABELS[by_slot['primary']['result']]}, zástupce {RESULT_LABELS[by_slot['secondary']['result']]}."
                        )
                    )
                for resolution in state["resolutions"]:
                    story.append(
                        text(
                            f"{format_datetime(resolution['decided_at'])} · {resolution['decider_name']} · výsledek {RESULT_LABELS[resolution['final_result']]} · {resolution['final_note'] or 'Bez poznámky'} · {'platné' if resolution['active'] else 'zneplatněné'}",
                            small,
                        )
                    )
    if not conflict_found:
        story.append(text("V reportovaných verzích nejsou žádné rozpory dvojí kontroly."))
    story.extend([PageBreak(), text("5. Kdo a kdy test provedl", heading)])
    performer_rows: list[list[object]] = [["Verze", "Scénář", "Role v testu", "Tester", "Provedeno", "Výsledek"]]
    for item in version_data:
        for state in item["states"]:
            if state["scope"]["double_control"] and not state["both"]:
                continue
            for assignment in state["assignments"]:
                if assignment["result"]:
                    performer_rows.append(
                        [
                            item["version"]["number"],
                            state["scope"]["scenario_name"],
                            SLOT_LABELS[assignment["slot"]],
                            assignment["tester_name"] or "—",
                            format_datetime(assignment["result_created_at"]),
                            RESULT_LABELS[assignment["result"]],
                        ]
                    )
    story.append(
        table(
            performer_rows if len(performer_rows) > 1 else [["Zatím žádná dokončená provedení."]],
            [14 * mm, 45 * mm, 26 * mm, 32 * mm, 36 * mm, 20 * mm] if len(performer_rows) > 1 else [173 * mm],
        )
    )
    story.extend([Spacer(1, 5 * mm), text("6. Schválení nasazení", heading)])
    approval_rows: list[list[object]] = [["Verze", "Stav", "Schvalovatel", "Datum schválení", "Uzamčeno"]]
    for version in family:
        if version["status"] == "deployed":
            approval_rows.append(
                [
                    version["number"],
                    VERSION_STATUS_LABELS[version["status"]],
                    version["approver_name"],
                    format_date(version["approval_date"]),
                    format_datetime(version["deployed_at"]),
                ]
            )
    story.append(
        table(
            approval_rows if len(approval_rows) > 1 else [["Žádná verze v tomto reportu není označena jako nasazená."]],
            [18 * mm, 25 * mm, 45 * mm, 40 * mm, 45 * mm] if len(approval_rows) > 1 else [173 * mm],
        )
    )

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(regular, 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 9 * mm, f"Release Manager · NIS Chameleon · hlavní verze {main['number']}")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Strana {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
