# VPN Reset SOP

## Purpose
Restore remote VPN connectivity for employees experiencing dropped sessions, stale tokens, or authentication loops.

## Steps
1. Verify the user's internet connection works outside the VPN tunnel.
2. Confirm their account is not locked in Active Directory / SSO.
3. Have the user fully quit the VPN client (not just disconnect) and reopen it.
4. Clear cached VPN credentials and re-authenticate with MFA.
5. If MFA fails, reset the user's VPN token in the admin console and test reconnect.
6. Verify internal DNS resolution (e.g., intranet portal loads) after reconnecting.

## Escalation
Escalate to Network Ops (P2) if multiple users in the same region fail to connect or if the VPN gateway reports high packet loss.
