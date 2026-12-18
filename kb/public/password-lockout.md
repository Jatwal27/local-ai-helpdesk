# Password Lockout SOP

## Purpose
Unlock locked user accounts and safely reset forgotten passwords without bypassing identity verification.

## Steps
1. Verify the caller's identity via manager confirmation or secondary callback number on file.
2. Check account lockout logs for repeated failed attempts or unrecognized IP addresses.
3. If no suspicious activity is present, unlock the account in Active Directory / SSO.
4. Issue a temporary password with "change on next logon" enabled.
5. Advise the user to update saved credentials on mobile devices and mapped network drives to prevent repeat lockouts.

## Escalation
If lockout logs show brute-force or impossible-travel activity, treat as a Security incident (P1/P2), revoke active sessions, and notify Security Ops immediately.
