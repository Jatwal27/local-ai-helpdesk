# Business Email Compromise (BEC) & Wire Fraud Containment

## Trigger
Suspicious emails requesting urgent ACH/wire bank detail changes, gift cards, or executive payment approvals from lookalike or external domains.

## Containment Steps
1. Classify as P1 Critical Security incident if funds are pending release or credentials were entered.
2. Instruct Finance immediately via phone (out-of-band, never by replying to the email) to freeze the wire transfer and verify vendor banking details using the known phone number on file.
3. Capture full SMTP headers, sender domain, reply-to mismatch, and message ID.
4. Search the mail gateway for all recipients of the sender domain or subject and purge matching messages across mailboxes.
5. If any user clicked a link or entered SSO credentials, force password reset and revoke all active OAuth/SSO tokens.
6. Block the spoofed domain and sending IP at the email gateway and DNS filter.

## Escalation
Notify Security Ops and the Controller immediately; preserve raw `.eml` headers for fraud reporting.
