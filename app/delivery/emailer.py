import base64
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html
import os
import re
import smtplib
from typing import Dict, List
import httpx
import resend
from app.config import Settings
from app.security import sign_action_token


def _format_summary_html(summary: str) -> str:
    """Turn briefing markers into small labels while keeping the summary safe for HTML.

    The summary can come from external news content, so escape it first. The only HTML
    added after that is the badge markup we create here ourselves.
    """
    safe = html.escape(summary or "")
    safe = re.sub(
        r"\[(FORECAST|RUMOUR|OPINION)\]",
        lambda m: f"<span style='display:inline-block;background:#fef3c7;color:#92400e;font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;margin-right:4px;letter-spacing:0.4px;'>{m.group(1)}</span>",
        safe,
    )
    safe = re.sub(
        r"\[unverified(?:-citation)?\]",
        "<span style='display:inline-block;background:#fee2e2;color:#991b1b;font-size:10px;font-weight:700;padding:1px 5px;border-radius:4px;'>UNVERIFIED</span>",
        safe,
    )
    safe = re.sub(
        r"\[(\d+)\]",
        lambda m: f"<span style='display:inline-block;background:#eff6ff;color:#1d4ed8;font-size:11px;font-weight:700;padding:0px 5px;border-radius:4px;'>[{m.group(1)}]</span>",
        safe,
    )
    return safe


def build_briefing_html(
    briefing_id: int,
    briefing_date: str,
    items: List[Dict],
    user_email: str,
    verification_status: str = "verified",
    audio_path: str | None = None,
) -> str:
    """Build the complete HTML email for one daily briefing.

    Each story is rendered as its own card, with optional audio, source, and
    disagreement details included when the input data provides them.
    """
    settings = Settings()
    base = settings.base_url.rstrip("/")
    unsub_url = f"{base}/api/v1/unsubscribe?token={sign_action_token({'action': 'unsubscribe', 'email': user_email})}"
    pdf_url = f"{base}/api/v1/briefings/{briefing_date}/pdf"
    audio_url = f"{base}{audio_path}" if audio_path else ""

    # These numbers appear in the small summary row near the top of the email.
    contra_total = sum(len(it.get("contradictions", [])) for it in items)
    unique_sources = len({c["source"] for it in items for c in it.get("citations", {}).values()})
    ver_bg = "#dcfce7" if verification_status == "verified" else "#fef3c7"
    ver_fg = "#166534" if verification_status == "verified" else "#92400e"

    # Keep the audio section out of the email entirely when no audio file was created.
    audio_banner = ""
    if audio_url:
        audio_banner = (
            f"<tr><td style='padding:0 24px 16px 24px;'>"
            f"<table width='100%' cellpadding='0' cellspacing='0' style='background:#fffbeb;border:1px solid #fde68a;border-radius:10px;'>"
            f"<tr><td style='padding:14px 18px;'>"
            f"<div style='font-size:12px;font-weight:700;color:#92400e;text-transform:uppercase;letter-spacing:0.5px;'>Audio Morning Briefing</div>"
            f"<div style='font-size:13px;color:#78350f;margin:4px 0 10px 0;'>Prefer listening on your commute? Your 2-minute AI voice briefing is ready.</div>"
            f"<a href='{audio_url}' style='display:inline-block;background:#f59e0b;color:#111827;text-decoration:none;font-size:12px;font-weight:700;padding:8px 14px;border-radius:6px;margin-right:8px;'>Listen Now (MP3)</a>"
            f"<a href='{pdf_url}' style='display:inline-block;background:#1e293b;color:#ffffff;text-decoration:none;font-size:12px;font-weight:700;padding:8px 14px;border-radius:6px;'>Download PDF</a>"
            f"</td></tr></table></td></tr>"
        )

    # Build each story card separately, then join the cards into the email template.
    cards_html = []
    for idx, item in enumerate(items, start=1):
        # Feedback links carry signed tokens, so the server can verify the action
        # without trusting editable values from the email URL.
        up_tok = sign_action_token({"action": "feedback", "briefing_id": briefing_id, "item_id": item["id"], "rating": 1})
        dn_tok = sign_action_token({"action": "feedback", "briefing_id": briefing_id, "item_id": item["id"], "rating": -1})
        up_url = f"{base}/api/v1/feedback/email?token={up_tok}"
        dn_url = f"{base}/api/v1/feedback/email?token={dn_tok}"
        detail_url = f"{base}/item/{briefing_id}/{item['id']}"

        update_badge = ""
        if item.get("story_update_of"):
            update_badge = f"<div style='display:inline-block;background:#e0e7ff;color:#3730a3;font-size:10px;font-weight:700;padding:2px 8px;border-radius:999px;margin-bottom:6px;'>UPDATE ON: {html.escape(item['story_update_of'])}</div><br>"

        # Show a disagreement callout when the story has conflicting source claims.
        # At the moment, the card preview displays the first contradiction only.
        contra_html = ""
        if item.get("contradictions"):
            c0 = item["contradictions"][0]
            contra_html = (
                f"<table width='100%' cellpadding='0' cellspacing='0' style='margin:12px 0;background:#fef2f2;border-left:4px solid #dc2626;border-radius:6px;'>"
                f"<tr><td style='padding:10px 12px;font-size:12px;color:#7f1d1d;'>"
                f"<strong>Source Disagreement Flagged (Conf: {c0['confidence']}):</strong><br>"
                f"<span style='color:#991b1b;'>&bull; <b>{html.escape(c0['source_a'])}:</b> {html.escape(c0['claim_a'][:140])}</span><br>"
                f"<span style='color:#991b1b;'>&bull; <b>{html.escape(c0['source_b'])}:</b> {html.escape(c0['claim_b'][:140])}</span>"
                f"</td></tr></table>"
            )

        # A story image is optional; stories without one keep the same clean layout.
        hero_img = ""
        if item.get("images"):
            hero_img = f"<img src='{html.escape(item['images'][0])}' alt='Story visual' style='width:100%;max-height:200px;object-fit:cover;border-radius:8px;margin:10px 0;border:1px solid #e2e8f0;'>"

        # Turn citations into compact source links so readers can check the reporting.
        cites_pills = " ".join(
            f"<a href='{html.escape(c['url'])}' style='display:inline-block;background:#f1f5f9;color:#1e40af;text-decoration:none;font-size:11px;padding:4px 8px;border-radius:5px;margin:2px 4px 2px 0;'>[{k}] {html.escape(c['source'])}{' (' + html.escape(c['age']) + ')' if c.get('age') else ''}</a>"
            for k, c in item.get("citations", {}).items()
        )

        # Keep publication time and event date separate: they are not necessarily the same day.
        meta_line = f"Latest source: {html.escape(item.get('latest_published_at') or 'Recent')}"
        if item.get("event_date"):
            meta_line += f" &middot; Event: {html.escape(item['event_date'])}"

        # Assemble the story card after its optional sections and links are ready.
        cards_html.append(
            f"<tr><td style='padding:0 24px 16px 24px;'>"
            f"<table width='100%' cellpadding='0' cellspacing='0' style='background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;'>"
            f"<tr><td style='padding:18px 20px;'>"
            f"{update_badge}"
            f"<table width='100%' cellpadding='0' cellspacing='0'><tr>"
            f"<td style='vertical-align:top;'>"
            f"<span style='display:inline-block;background:#0f172a;color:#fbbf24;font-size:11px;font-weight:700;padding:2px 8px;border-radius:4px;margin-right:6px;'>#{idx}</span>"
            f"<span style='font-size:11px;color:#64748b;font-weight:600;'>Importance {item.get('importance', 0):.2f}</span>"
            f"</td>"
            f"<td align='right' style='vertical-align:top;'>"
            f"{'<span style=\"background:#fee2e2;color:#b91c1c;font-size:10px;font-weight:700;padding:3px 8px;border-radius:999px;\">CONTRADICTION</span>' if item.get('contradictions') else ''}"
            f"</td></tr></table>"
            f"<h2 style='margin:8px 0 4px 0;font-size:18px;line-height:1.3;color:#0f172a;'>{html.escape(item['label'])}</h2>"
            f"<div style='font-size:11px;color:#64748b;margin-bottom:10px;'>{meta_line}</div>"
            f"{hero_img}"
            f"<p style='margin:0 0 12px 0;font-size:14px;line-height:1.6;color:#334155;'>{_format_summary_html(item['summary'])}</p>"
            f"{contra_html}"
            f"<div style='margin:10px 0 14px 0;'>{cites_pills}</div>"
            f"<table width='100%' cellpadding='0' cellspacing='0' style='border-top:1px solid #f1f5f9;padding-top:10px;'><tr>"
            f"<td><a href='{detail_url}' style='font-size:12px;font-weight:700;color:#0f172a;text-decoration:none;'>Inspect Claims &rarr;</a></td>"
            f"<td align='right'>"
            f"<a href='{up_url}' style='display:inline-block;background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;text-decoration:none;font-size:11px;font-weight:700;padding:5px 10px;border-radius:6px;margin-right:6px;'>&#128077; Useful</a>"
            f"<a href='{dn_url}' style='display:inline-block;background:#fff1f2;color:#9f1239;border:1px solid #fecdd3;text-decoration:none;font-size:11px;font-weight:700;padding:5px 10px;border-radius:6px;'>&#128078; Skip</a>"
            f"</td></tr></table>"
            f"</td></tr></table></td></tr>"
        )

    # The outer table-based layout is intentional: it is more consistently supported
    # by email clients than modern page-layout CSS.
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
        f"<body style='margin:0;padding:0;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Arial,sans-serif;'>"
        f"<table width='100%' cellpadding='0' cellspacing='0' style='background:#f1f5f9;padding:24px 10px;'><tr><td align='center'>"
        f"<table width='100%' cellpadding='0' cellspacing='0' style='max-width:640px;background:#f8fafc;border-radius:16px;overflow:hidden;border:1px solid #e2e8f0;'>"
        f"<tr><td style='background:#0f172a;padding:24px;color:#ffffff;'>"
        f"<div style='font-size:11px;font-weight:700;letter-spacing:1.2px;color:#fbbf24;text-transform:uppercase;'>Newsflash Intelligence Agent &middot; PGCP-AI-007</div>"
        f"<h1 style='margin:6px 0 8px 0;font-size:24px;line-height:1.2;color:#ffffff;'>Daily Executive Briefing</h1>"
        f"<div style='font-size:13px;color:#cbd5e1;'>{html.escape(briefing_date)} &nbsp;&middot;&nbsp; "
        f"<span style='display:inline-block;background:{ver_bg};color:{ver_fg};font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;text-transform:uppercase;'>{html.escape(verification_status)}</span>"
        f"</div></td></tr>"
        f"<tr><td style='padding:16px 24px;'>"
        f"<table width='100%' cellpadding='0' cellspacing='0' style='background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;'><tr>"
        f"<td width='33%' align='center' style='padding:10px;border-right:1px solid #f1f5f9;'><div style='font-size:18px;font-weight:800;color:#0f172a;'>{len(items)}</div><div style='font-size:11px;color:#64748b;'>Top Stories</div></td>"
        f"<td width='33%' align='center' style='padding:10px;border-right:1px solid #f1f5f9;'><div style='font-size:18px;font-weight:800;color:#0f172a;'>{unique_sources}</div><div style='font-size:11px;color:#64748b;'>Cited Sources</div></td>"
        f"<td width='34%' align='center' style='padding:10px;'><div style='font-size:18px;font-weight:800;color:{'#dc2626' if contra_total else '#059669'};'>{contra_total}</div><div style='font-size:11px;color:#64748b;'>Contradictions</div></td>"
        f"</tr></table></td></tr>"
        f"{audio_banner}"
        f"{''.join(cards_html)}"
        f"<tr><td align='center' style='padding:16px 24px 28px 24px;'>"
        f"<a href='{base}/' style='display:inline-block;background:#0f172a;color:#ffffff;text-decoration:none;font-size:13px;font-weight:700;padding:12px 22px;border-radius:8px;'>Open Interactive Dashboard</a>"
        f"<div style='margin-top:14px;font-size:11px;color:#64748b;'>"
        f"<a href='{base}/profile' style='color:#475569;text-decoration:underline;'>Edit Domain Profile</a> &nbsp;&middot;&nbsp; "
        f"<a href='{unsub_url}' style='color:#475569;text-decoration:underline;'>Unsubscribe</a>"
        f"</div></td></tr></table></td></tr></table></body></html>"
    )


def send_email(to_email: str, subject: str, html_body: str, attachment_path: str | None = None) -> tuple[bool, str]:
    """Send the briefing email, trying Resend first and SMTP as a fallback.

    The boolean in the return value tells the caller whether a provider reported
    success; the message explains which provider was used or what failed.
    """
    settings = Settings()
    if not to_email:
        return False, "No recipient email configured in Domain Profile."

    # Resend is the preferred provider when its API key is configured.
    if settings.resend_api_key.strip():
        try:
            resend.api_key = settings.resend_api_key.strip()
            payload = {"from": settings.email_from, "to": [to_email], "subject": subject, "html": html_body}
            if attachment_path and os.path.exists(attachment_path):
                with open(attachment_path, "rb") as f:
                    payload["attachments"] = [
                        {"filename": os.path.basename(attachment_path), "content": base64.b64encode(f.read()).decode("utf-8")}
                    ]
            resend.Emails.send(payload)
            return True, "Sent via Resend API"
        except Exception as exc:
            resend_err = str(exc)
    else:
        resend_err = "RESEND_API_KEY not set"

    # Fall back to SMTP when Resend is unavailable or its send attempt fails.
    if settings.smtp_user.strip() and settings.smtp_password.strip():
        try:
            msg = MIMEMultipart("mixed")
            msg["Subject"] = subject
            msg["From"] = settings.smtp_user.strip()
            msg["To"] = to_email
            alt = MIMEMultipart("alternative")
            alt.attach(MIMEText(html_body, "html"))
            msg.attach(alt)
            if attachment_path and os.path.exists(attachment_path):
                with open(attachment_path, "rb") as f:
                    part = MIMEApplication(f.read(), _subtype="pdf")
                    part.add_header("Content-Disposition", "attachment", filename=os.path.basename(attachment_path))
                    msg.attach(part)
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.starttls()
                server.login(settings.smtp_user.strip(), settings.smtp_password.strip())
                server.sendmail(settings.smtp_user.strip(), [to_email], msg.as_string())
            return True, "Sent via Gmail SMTP"
        except Exception as exc:
            return False, f"SMTP error: {exc}"

    return False, f"No email provider configured ({resend_err}; SMTP_USER/SMTP_PASSWORD not set)."


def send_telegram_briefing(briefing_date: str, items: List[Dict]) -> None:
    """Send a compact text version of the briefing to the configured Telegram chat."""
    settings = Settings()
    # Telegram is optional, so a missing token or chat ID simply disables this delivery path.
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return
    # Telegram messages use Markdown formatting, so keep in mind that story text
    # should be escaped before sending if it can contain Markdown control characters.
    lines = [f"*Newsflash Briefing ({briefing_date})*"] + [f"\n*{i}. {it['label']}*\n{it['summary']}" for i, it in enumerate(items, start=1)]
    try:
        # Telegram limits message size; this cap keeps the request below that limit.
        # The response is currently not inspected, so API-side failures may go unnoticed.
        httpx.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage", json={"chat_id": settings.telegram_chat_id, "text": "\n".join(lines)[:4000], "parse_mode": "Markdown"}, timeout=10.0)
    except Exception:
        pass
