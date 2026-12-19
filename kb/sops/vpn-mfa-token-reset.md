# Remote VPN & MFA Token Reset Runbook

## Symptoms
Remote users experience repeated VPN disconnects, 10-second session drops, or infinite MFA push/token authentication loops while normal internet browsing works.

## Resolution Steps
1. Confirm the user's local internet works outside the VPN and check Active Directory / SSO to verify the account is not locked.
2. Have the user fully quit the VPN client from the system tray (do not just click Disconnect) and relaunch it.
3. Clear cached VPN session profiles and re-authenticate with MFA.
4. If MFA push or TOTP codes fail repeatedly, inspect time sync on the user's phone and reset the user's VPN/MFA token in the identity admin console.
5. Re-enroll MFA using an out-of-band identity check (manager confirmation or callback number on file) and test internal intranet DNS resolution.

## Escalation
Escalate to Network Ops (P2) if multiple remote users report gateway drops simultaneously.
