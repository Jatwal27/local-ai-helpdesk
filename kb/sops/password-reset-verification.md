# Password Reset & Identity Verification Policy

## Mandatory Verification
Help desk technicians must never reset a password or unlock an account based solely on an unverified email or chat message.

## Procedure
1. Verify caller identity using at least one approved method:
   - Callback to the employee's phone number registered in HRIS, OR
   - Direct confirmation from the employee's manager in SSO/Slack.
2. Check AD/SSO lockout logs for source IP and failure count before unlocking.
3. If lockouts come from stale mobile mail apps or mapped drives after a recent password change, unlock the account and instruct the user to update cached credentials on their phone and laptop.
4. Issue a one-time temporary password with "Change password at next logon" enabled; never send temporary passwords to personal email addresses.

## Security Escalation
If lockout logs show brute-force attempts or impossible-travel sign-ins from unfamiliar countries, revoke all active sessions immediately and escalate to Security Ops as P1/P2.
