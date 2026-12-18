# Phishing Triage SOP

## Purpose
Contain suspected phishing or business email compromise (BEC) attempts and limit financial or credential exposure.

## Steps
1. Instruct the user not to click links, open attachments, or reply to the suspicious email.
2. Collect full email headers, sender domain, subject line, and any target URLs/attachments.
3. Check the email gateway for other recipients who received the same message or domain and quarantine matches.
4. If the user clicked a link or entered credentials, reset their password immediately and revoke all active SSO/OAuth sessions.
5. If wire-transfer or banking changes are involved, notify Finance and Security Ops immediately to halt payment.
6. Block the sender domain and known malicious indicators at the mail gateway and firewall.

## Escalation
Escalate confirmed credential compromise or active wire-fraud attempts to Security Ops as P1 Critical.
