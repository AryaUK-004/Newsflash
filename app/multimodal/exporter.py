import html
import os
from typing import Dict, List
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from app.config import get_settings

settings = get_settings()

NAVY = colors.HexColor("#0f172a")
AMBER = colors.HexColor("#f59e0b")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748b")
CARD_BG = colors.HexColor("#f8fafc")
BORDER = colors.HexColor("#e2e8f0")
RED_BG = colors.HexColor("#fef2f2")
RED_BORDER = colors.HexColor("#dc2626")
RED_TEXT = colors.HexColor("#991b1b")


def export_static_html(briefing_date: str, items: List[Dict]) -> str:
    out_dir = os.path.join(settings.data_dir, "exports", "static")
    os.makedirs(out_dir, exist_ok=True)
    cards = "".join(
        f"<article style='border:1px solid #e5e7eb;padding:16px;margin-bottom:16px;border-radius:8px;'><h2>{i}. {html.escape(it['label'])}</h2><p>{html.escape(it['summary'])}</p></article>"
        for i, it in enumerate(items, start=1)
    )
    out_file = os.path.join(out_dir, "index.html")
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(f"<!doctype html><html><body style='font-family:system-ui;max-width:760px;margin:2rem auto;'><h1>Newsflash {briefing_date}</h1>{cards}</body></html>")
    return out_file


def export_briefing_pdf(briefing_date: str, items: List[Dict]) -> str:
    """Stylish Executive Dossier PDF using ReportLab tables, typography & clickable citations."""
    out_dir = os.path.join(settings.data_dir, "exports")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"newsflash_{briefing_date}.pdf")

    doc = SimpleDocTemplate(out_file, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=16 * mm)
    base_styles = getSampleStyleSheet()

    s_kicker = ParagraphStyle("Kicker", parent=base_styles["Normal"], fontSize=8.5, textColor=AMBER, fontName="Helvetica-Bold", spaceAfter=3)
    s_title = ParagraphStyle("HeroTitle", parent=base_styles["Title"], fontSize=20, textColor=colors.white, fontName="Helvetica-Bold", leading=24, spaceAfter=4)
    s_sub = ParagraphStyle("HeroSub", parent=base_styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#cbd5e1"))
    s_kpi_num = ParagraphStyle("KpiNum", parent=base_styles["Normal"], fontSize=14, textColor=NAVY, fontName="Helvetica-Bold", alignment=1)
    s_kpi_lbl = ParagraphStyle("KpiLbl", parent=base_styles["Normal"], fontSize=8, textColor=MUTED, alignment=1)
    s_card_meta = ParagraphStyle("CardMeta", parent=base_styles["Normal"], fontSize=8.5, textColor=MUTED, spaceAfter=4)
    s_card_title = ParagraphStyle("CardTitle", parent=base_styles["Heading2"], fontSize=13, textColor=NAVY, fontName="Helvetica-Bold", leading=16, spaceAfter=5)
    s_body = ParagraphStyle("Body", parent=base_styles["BodyText"], fontSize=10, textColor=SLATE, leading=14.5, spaceAfter=6)
    s_cites = ParagraphStyle("Cites", parent=base_styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#1d4ed8"), leading=12)
    s_contra = ParagraphStyle("Contra", parent=base_styles["Normal"], fontSize=8.5, textColor=RED_TEXT, leading=12)

    contra_total = sum(len(it.get("contradictions", [])) for it in items)
    unique_sources = len({c["source"] for it in items for c in it.get("citations", {}).values()})

    story = []
    # Dark Navy Executive Banner
    banner = Table(
        [[[
            Paragraph("NEWSFLASH INTELLIGENCE AGENT  |  PGCP-AI-007", s_kicker),
            Paragraph(f"Executive Briefing Dossier - {escape(briefing_date)}", s_title),
            Paragraph("Autonomous Multi-Source Clustering, NLI Claim Verification &amp; Contradiction Radar", s_sub),
        ]]],
        colWidths=[178 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("TOPPADDING", (0, 0), (-1, -1), 14),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("LINEBELOW", (0, 0), (-1, -1), 3, AMBER),
    ]))
    story.append(banner)
    story.append(Spacer(1, 8))

    # KPI Scorecard Strip
    kpi = Table(
        [[
            [Paragraph(str(len(items)), s_kpi_num), Paragraph("TOP STORIES", s_kpi_lbl)],
            [Paragraph(str(unique_sources), s_kpi_num), Paragraph("VERIFIED SOURCES", s_kpi_lbl)],
            [Paragraph(str(contra_total), s_kpi_num), Paragraph("CONTRADICTIONS", s_kpi_lbl)],
        ]],
        colWidths=[59 * mm, 59 * mm, 60 * mm],
    )
    kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CARD_BG),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(kpi)
    story.append(Spacer(1, 12))

    # Story Cards
    for idx, it in enumerate(items, start=1):
        meta_parts = [f"<b>#{idx}</b>", f"Importance: {it.get('importance', 0):.2f}"]
        if it.get("latest_published_at"):
            meta_parts.append(f"Latest: {escape(str(it['latest_published_at']))}")
        if it.get("event_date"):
            meta_parts.append(f"Event: {escape(str(it['event_date']))}")

        cite_links = "  |  ".join(
            f"<link href='{escape(c['url'])}'>[{escape(str(k))}] {escape(c['source'])}</link>"
            for k, c in it.get("citations", {}).items()
        )

        card_elems = [
            Paragraph(" &middot; ".join(meta_parts), s_card_meta),
            Paragraph(escape(it["label"]), s_card_title),
            Paragraph(escape(it["summary"]), s_body),
        ]

        if it.get("contradictions"):
            c0 = it["contradictions"][0]
            contra_box = Table(
                [[Paragraph(f"<b>SOURCE DISAGREEMENT (Conf: {c0['confidence']}):</b> {escape(c0['source_a'])} vs {escape(c0['source_b'])}", s_contra)]],
                colWidths=[168 * mm],
            )
            contra_box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), RED_BG),
                ("LINEBEFORE", (0, 0), (-1, -1), 3, RED_BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]))
            card_elems.append(contra_box)
            card_elems.append(Spacer(1, 5))

        if cite_links:
            card_elems.append(Paragraph(f"<b>Sources:</b> {cite_links}", s_cites))

        card = Table([[card_elems]], colWidths=[178 * mm])
        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("LINEBEFORE", (0, 0), (-1, -1), 3, NAVY),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ]))
        story.append(card)
        story.append(Spacer(1, 9))

    doc.build(story)
    return out_file
