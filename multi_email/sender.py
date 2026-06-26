"""
sender.py — Multi-provider email sending with automatic fallback.

First success in the provider list wins; all failures are logged.
"""

import os
import json
import smtplib
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

import requests as _http


# ── Env loader (used at import time for backward-compat) ──────────────────────

def load_methods(env_var: str = "EMAIL_SEND_METHODS") -> list:
    """Parse the JSON method list from *env_var*. Returns [] on error."""
    raw = os.environ.get(env_var, "[]")
    try:
        methods = json.loads(raw)
        if not isinstance(methods, list):
            print(f"[multi-email] {env_var} must be a JSON array — email disabled")
            return []
        if methods:
            print(f"[multi-email] methods loaded: {[m.get('method', '?') for m in methods]}")
        return methods
    except json.JSONDecodeError as exc:
        print(f"[multi-email] {env_var} JSON parse error: {exc} — email disabled")
        return []


# Module-level default loaded once at import; callers can pass their own list.
_DEFAULT_METHODS: list = load_methods()


# ── Shared SMTP helper ────────────────────────────────────────────────────────

def _send_smtp(label, host, port, user, pwd, from_addr, to, subject, html) -> bool:
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to
        msg.attach(MIMEText(html, "html"))
        with smtplib.SMTP(host, port, timeout=12) as s:
            s.ehlo()
            s.starttls()
            s.login(user, pwd)
            s.send_message(msg)
        print(f"  [{label}] + Sent via {from_addr}")
        return True
    except smtplib.SMTPAuthenticationError:
        print(f"  [{label}] x Auth failed — check credentials")
        return False
    except OSError as exc:
        print(f"  [{label}] x Network error: {exc}")
        return False
    except Exception as exc:
        print(f"  [{label}] x {exc}")
        return False


# ── Per-provider senders ──────────────────────────────────────────────────────

def _try_gsmtp(to, subject, html, p) -> bool:
    """
    Gmail personal SMTP (TLS port 587).
    Needs a Gmail App Password (not your real password).
    Works locally; BLOCKED on most cloud hosts (Railway, Heroku, etc.).
    Setup: Google Account → Security → 2-Step Verification → App Passwords
    """
    user, pwd = p.get("user", ""), p.get("password", "")
    feml = p.get("from_email", user)
    fname = p.get("from_name", "")
    if not user or not pwd:
        print("  [GSMTP] Missing user/password — skip")
        return False
    addr = f"{fname} <{feml}>" if fname else feml
    return _send_smtp("GSMTP", "smtp.gmail.com", 587, user, pwd, addr, to, subject, html)


def _try_brevo(to, subject, html, p) -> bool:
    """
    Brevo HTTPS API. 300 emails/day free.
    Supports Gmail sender after dashboard verification.
    Add multiple BREVO entries (different accounts) for higher daily volume.
    Setup: brevo.com → Senders & IPs → verify Gmail → API Keys → copy key
    """
    api_key = p.get("api_key", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    if not api_key or not feml:
        print("  [BREVO] Missing api_key/from_email — skip")
        return False
    try:
        r = _http.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": api_key, "Content-Type": "application/json"},
            json={
                "sender": {"name": fname, "email": feml},
                "to": [{"email": to}],
                "subject": subject,
                "htmlContent": html,
            },
            timeout=12,
        )
        if r.status_code in (200, 201):
            print(f"  [BREVO] + Sent via {feml}")
            return True
        body = r.text.lower()
        if r.status_code == 400 and any(w in body for w in ("daily", "limit", "quota")):
            print(f"  [BREVO] x Daily limit reached ({feml}) — next")
            return False
        if r.status_code == 401:
            print(f"  [BREVO] x Invalid API key — skip")
            return False
        print(f"  [BREVO] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [BREVO] x {exc}")
        return False


def _try_gwork(to, subject, html, p) -> bool:
    """
    Google Workspace SMTP (TLS port 587). Paid ~Rs125/mo per user.
    Works on Railway/cloud. ~2000 emails/day. Send from @yourdomain.com.
    Setup: workspace.google.com → buy plan → create user → use as SMTP
    """
    user, pwd = p.get("user", ""), p.get("password", "")
    feml = p.get("from_email", user)
    fname = p.get("from_name", "")
    if not user or not pwd:
        print("  [GWORK] Missing user/password — skip")
        return False
    addr = f"{fname} <{feml}>" if fname else feml
    return _send_smtp("GWORK", "smtp.gmail.com", 587, user, pwd, addr, to, subject, html)


def _try_ses(to, subject, html, p) -> bool:
    """
    Amazon SES SMTP (TLS port 587).
    No free tier outside AWS EC2. $0.10 per 1000 emails — cheapest at scale.
    Regions: ap-south-1 (Mumbai), us-east-1, ap-southeast-1.
    Setup:
      1. AWS Console → SES → Verified Identities → verify sender email
      2. Request Production Access (sandbox→production, ~24 hr)
      3. SES → SMTP Settings → Create SMTP Credentials → copy user + password
    """
    user, pwd = p.get("user", ""), p.get("password", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "")
    region = p.get("region", "ap-south-1")
    if not user or not pwd or not feml:
        print("  [SES] Missing user/password/from_email — skip")
        return False
    host = f"email-smtp.{region}.amazonaws.com"
    addr = f"{fname} <{feml}>" if fname else feml
    return _send_smtp("SES", host, 587, user, pwd, addr, to, subject, html)


def _try_mailgun(to, subject, html, p) -> bool:
    """
    Mailgun HTTPS API. 100 emails/day free (Flex plan).
    Needs a sending domain (e.g. mg.yourdomain.com). Cannot use Gmail directly.
    EU accounts: set base_url to https://api.eu.mailgun.net
    Setup:
      1. mailgun.com → Sending → Domains → Add domain → add DNS records
      2. API Keys → create private key
    """
    api_key = p.get("api_key", "")
    domain = p.get("domain", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    base_url = p.get("base_url", "https://api.mailgun.net")
    if not api_key or not domain or not feml:
        print("  [MAILGUN] Missing api_key/domain/from_email — skip")
        return False
    addr = f"{fname} <{feml}>" if fname else feml
    try:
        r = _http.post(
            f"{base_url}/v3/{domain}/messages",
            auth=("api", api_key),
            data={"from": addr, "to": [to], "subject": subject, "html": html},
            timeout=12,
        )
        if r.status_code in (200, 202):
            print(f"  [MAILGUN] + Sent via {feml}")
            return True
        if r.status_code == 429:
            print("  [MAILGUN] x Rate limit — next")
            return False
        if r.status_code == 401:
            print("  [MAILGUN] x Invalid API key — skip")
            return False
        print(f"  [MAILGUN] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [MAILGUN] x {exc}")
        return False


def _try_mailjet(to, subject, html, p) -> bool:
    """
    Mailjet HTTPS API. 200 emails/day free, 6000/month. EU/GDPR compliant.
    Supports Gmail sender after verification. Needs api_key + api_secret.
    Setup:
      1. mailjet.com → free account
      2. Senders & Domains → Add sender → verify your Gmail
      3. API Keys → copy API Key AND Secret Key
    """
    api_key = p.get("api_key", "")
    api_secret = p.get("api_secret", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    if not api_key or not api_secret or not feml:
        print("  [MAILJET] Missing api_key/api_secret/from_email — skip")
        return False
    try:
        r = _http.post(
            "https://api.mailjet.com/v3.1/send",
            auth=(api_key, api_secret),
            json={
                "Messages": [
                    {
                        "From": {"Email": feml, "Name": fname},
                        "To": [{"Email": to}],
                        "Subject": subject,
                        "HTMLPart": html,
                    }
                ]
            },
            timeout=12,
        )
        if r.status_code in (200, 201):
            status = r.json().get("Messages", [{}])[0].get("Status", "")
            if status == "success":
                print(f"  [MAILJET] + Sent via {feml}")
                return True
            print(f"  [MAILJET] x Status={status}: {r.text[:200]}")
            return False
        if r.status_code == 429:
            print("  [MAILJET] x Rate limit — next")
            return False
        if r.status_code == 401:
            print("  [MAILJET] x Invalid credentials — skip")
            return False
        print(f"  [MAILJET] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [MAILJET] x {exc}")
        return False


def _try_mailersend(to, subject, html, p) -> bool:
    """
    MailerSend HTTPS API. 3000 emails/month free — most generous free tier.
    Needs own domain. Cannot use Gmail directly.
    Setup:
      1. mailersend.com → free account
      2. Domains → Add domain → verify DNS records
      3. API Tokens → Generate token
    """
    api_key = p.get("api_key", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    if not api_key or not feml:
        print("  [MAILERSEND] Missing api_key/from_email — skip")
        return False
    try:
        r = _http.post(
            "https://api.mailersend.com/v1/email",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": {"email": feml, "name": fname},
                "to": [{"email": to}],
                "subject": subject,
                "html": html,
            },
            timeout=12,
        )
        if r.status_code in (200, 202):
            print(f"  [MAILERSEND] + Sent via {feml}")
            return True
        if r.status_code == 429:
            print("  [MAILERSEND] x Rate limit — next")
            return False
        if r.status_code == 401:
            print("  [MAILERSEND] x Invalid token — skip")
            return False
        print(f"  [MAILERSEND] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [MAILERSEND] x {exc}")
        return False


def _try_resend(to, subject, html, p) -> bool:
    """
    Resend HTTPS API. 3000 emails/month free. Needs own domain.
    Setup: resend.com → add domain → verify DNS → API Keys → create key
    """
    api_key = p.get("api_key", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    if not api_key or not feml:
        print("  [RESEND] Missing api_key/from_email — skip")
        return False
    try:
        sender = f"{fname} <{feml}>" if fname else feml
        r = _http.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={"from": sender, "to": [to], "subject": subject, "html": html},
            timeout=12,
        )
        if r.status_code in (200, 201):
            print(f"  [RESEND] + Sent via {feml}")
            return True
        if r.status_code == 429:
            print("  [RESEND] x Rate limit — next")
            return False
        if r.status_code == 403:
            print("  [RESEND] x Invalid API key — skip")
            return False
        print(f"  [RESEND] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [RESEND] x {exc}")
        return False


def _try_sendgrid(to, subject, html, p) -> bool:
    """
    SendGrid HTTPS API. 100 emails/day free. Needs own domain.
    Setup: sendgrid.com → Settings → Sender Authentication → verify domain
           → API Keys → create key with Mail Send permission
    """
    api_key = p.get("api_key", "")
    feml = p.get("from_email", "")
    fname = p.get("from_name", "Support")
    if not api_key or not feml:
        print("  [SENDGRID] Missing api_key/from_email — skip")
        return False
    try:
        r = _http.post(
            "https://api.sendgrid.com/v3/mail/send",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "personalizations": [{"to": [{"email": to}]}],
                "from": {"email": feml, "name": fname},
                "subject": subject,
                "content": [{"type": "text/html", "value": html}],
            },
            timeout=12,
        )
        if r.status_code in (200, 202):
            print(f"  [SENDGRID] + Sent via {feml}")
            return True
        if r.status_code == 429:
            print("  [SENDGRID] x Daily limit — next")
            return False
        if r.status_code == 401:
            print("  [SENDGRID] x Invalid API key — skip")
            return False
        print(f"  [SENDGRID] x {r.status_code}: {r.text[:200]}")
        return False
    except Exception as exc:
        print(f"  [SENDGRID] x {exc}")
        return False


# ── Dispatch table ────────────────────────────────────────────────────────────

_SENDERS = {
    "GSMTP": _try_gsmtp,
    "BREVO": _try_brevo,
    "GWORK": _try_gwork,
    "SES": _try_ses,
    "MAILGUN": _try_mailgun,
    "MAILJET": _try_mailjet,
    "MAILERSEND": _try_mailersend,
    "RESEND": _try_resend,
    "SENDGRID": _try_sendgrid,
}


# ── Public API ────────────────────────────────────────────────────────────────

def send_email(
    to: str,
    subject: str,
    html_body: str,
    *,
    methods: list | None = None,
    test_mode: bool = False,
) -> bool:
    """
    Send an email, trying each provider in *methods* (or EMAIL_SEND_METHODS
    from the environment) in order. Returns True on first success, False only
    when every provider fails.

    Parameters
    ----------
    to        : Recipient email address.
    subject   : Email subject line.
    html_body : HTML body of the email.
    methods   : Override the default provider list for this call.
                Each entry is a dict with at least {"method": "BREVO", ...}.
    test_mode : If True, log the email but do not actually send it.
    """
    if test_mode:
        sep = "-" * 55
        print(f"\n{sep}")
        print(f"  [TEST EMAIL]  To: {to}")
        print(f"  Subject: {subject}")
        print(f"{sep}\n")
        return True

    active = methods if methods is not None else _DEFAULT_METHODS
    if not active:
        print("[multi-email] WARNING: no methods configured — email skipped")
        return False

    n = len(active)
    print(f"\n  Sending email -> {to} | {subject}")
    for i, entry in enumerate(active):
        method = entry.get("method", "").upper()
        fn = _SENDERS.get(method)
        if not fn:
            print(f"  [{i + 1}/{n}] Unknown method '{method}' — skip")
            continue
        print(f"  [{i + 1}/{n}] Trying {method}...")
        try:
            if fn(to, subject, html_body, entry):
                return True
        except Exception as exc:
            print(f"  [{method}] Unexpected error: {exc}")
        time.sleep(0.3)

    print(f"  x All {n} email methods failed -> {to}")
    return False
