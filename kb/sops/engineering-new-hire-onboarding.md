# Engineering New-Hire Onboarding Runbook

## Scope
Standard workstation, identity, and developer tool provisioning for incoming Engineering hires prior to Day 1.

## Provisioning Checklist
1. Confirm start date, hiring manager, team, and laptop preference (MacBook Pro or ThinkPad) from the HR onboarding ticket.
2. Create the Active Directory / SSO user and add to `ENG-All` plus the team security group.
3. Provision email, Slack, MFA enrollment, and VPN profile; deliver temporary login credentials to the hiring manager only (never to a personal email).
4. Assign developer access: GitHub organization invite (SSO-enforced), Jira/Linear seat, AWS SSO read-only sandbox role, and standard IDE/Docker licenses.
5. Enroll laptop in MDM, verify FileVault/BitLocker disk encryption and EDR agent are active, and confirm Wi-Fi + VPN profiles.
6. Schedule a 15-minute Day-1 login and SSH/GPG key verification check.

## Escalation
Production cloud or database write access requires written approval from the Engineering Director via a separate access ticket.
