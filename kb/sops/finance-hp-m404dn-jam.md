# 3rd Floor Finance HP LaserJet M404dn Paper Jam Runbook

## Asset Info
- Printer: `FIN-PRN-03` (HP LaserJet Pro M404dn), 3rd Floor Finance Copy Alcove
- Common Faults: Paper jam error 404, Tray 2 feed stall, rear duplexer jam

## Resolution Steps
1. Power off `FIN-PRN-03` and wait 10 seconds before opening doors.
2. Pull out Tray 2 completely and inspect the pickup roller for skewed or damp letterhead stock.
3. Open the rear access door and fuser flap; gently pull jammed sheets straight out in the paper path direction to avoid tearing scraps onto the fuser roller.
4. Verify Tray 2 side guides sit flush against the paper stack without bowing sheets.
5. Close all doors firmly, power on, and print a configuration page.
6. If jobs remain stuck on `PRINTSRV-01`, clear stalled jobs in the `FIN-PRN-03` queue and restart the Windows Print Spooler service.

## Escalation
Log a hardware maintenance request with the managed print vendor if the jam sensor trips with no paper present or if fuser film is torn.
