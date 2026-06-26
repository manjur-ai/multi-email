"""
multi-email — Multi-provider email with automatic fallback.

Usage
-----
Configure via environment variable or pass methods directly:

    # Option 1: environment variable (JSON array)
    export EMAIL_SEND_METHODS='[
      {"method":"BREVO", "api_key":"xkeysib-...", "from_email":"you@gmail.com", "from_name":"MyApp"},
      {"method":"SENDGRID", "api_key":"SG.xxx", "from_email":"noreply@yourdomain.com", "from_name":"MyApp"}
    ]'

    from multi_email import send_email
    send_email("user@example.com", "Hello", "<p>Hi!</p>")

    # Option 2: pass methods directly (overrides env var)
    from multi_email import send_email
    methods = [{"method": "RESEND", "api_key": "re_xxx", "from_email": "hi@yourdomain.com", "from_name": "MyApp"}]
    send_email("user@example.com", "Hello", "<p>Hi!</p>", methods=methods)

Supported providers
-------------------
  GSMTP       Gmail personal SMTP (local dev only; blocked on most cloud hosts)
  BREVO       300 emails/day free — best free option, supports Gmail sender
  GWORK       Google Workspace SMTP (~2000/day, paid ~Rs125/mo)
  SES         Amazon SES SMTP — cheapest at scale ($0.10/1000)
  MAILGUN     100/day free (Flex plan), needs own domain
  MAILJET     200/day free, EU/GDPR friendly, supports Gmail sender
  MAILERSEND  3000/month free, needs own domain
  RESEND      3000/month free, needs own domain
  SENDGRID    100/day free, needs own domain

Provider config keys
--------------------
  GSMTP      : user, password, from_email, from_name
  BREVO      : api_key, from_email, from_name
  GWORK      : user, password, from_email, from_name
  SES        : user, password, from_email, from_name, region
               region: ap-south-1 (Mumbai) | us-east-1 | ap-southeast-1
  MAILGUN    : api_key, domain, from_email, from_name
               base_url (optional): https://api.eu.mailgun.net for EU
  MAILJET    : api_key, api_secret, from_email, from_name
  MAILERSEND : api_key, from_email, from_name
  RESEND     : api_key, from_email, from_name
  SENDGRID   : api_key, from_email, from_name
"""

from .sender import send_email, load_methods

__all__ = ["send_email", "load_methods"]
__version__ = "1.0.0"
