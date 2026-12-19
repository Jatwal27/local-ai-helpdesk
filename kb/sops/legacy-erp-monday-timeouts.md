# Legacy ERP Monday Morning Timeouts & Freezes

## Symptoms
Accounting and Finance users report the legacy ERP / accounting client freezing, hanging on invoice posting, or throwing database lock timeouts every Monday between 8:00 AM and 10:30 AM.

## Root Cause
Weekly Sunday night GL batch reconciliation and SQL index rebuild jobs occasionally overrun into Monday morning, holding table locks on `ERP-SQL-01` and exhausting the application connection pool.

## Remediation Steps
1. Check scheduled job status on `ERP-SQL-01` (`Weekly_GL_Reconcile` and `Index_Maint`) to verify whether the batch job is still running or blocked.
2. Inspect active blocking sessions (`sp_who2` / Activity Monitor) and confirm whether the ERP app service pool on `ERP-APP-01` has hit max connections.
3. Do NOT hard-kill an active GL posting transaction; wait for rollback/completion or coordinate with the Finance Lead before terminating a hung read-only reporting query.
4. Once blocking clears, restart the `ERP-SessionBroker` Windows service on `ERP-APP-01` and have affected accounting users relaunch the client.

## Escalation
Escalate to Database Admin / App Ops (P2 High) if `ERP-SQL-01` lock waits exceed 15 minutes during payroll or month-end close.
