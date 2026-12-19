# West Wing Cisco Catalyst 9200L Switch Outage (IDF-2B)

## Symptoms
Workstations and VoIP phones across the West Wing drop offline simultaneously. Access switches in closet IDF-2B display solid amber uplink or SYST LEDs.

## Triage & Recovery
1. Treat as P1 Critical if multiple desks or VoIP phones are affected.
2. Check UPS battery health and PDU load in IDF-2B before cycling power.
3. Inspect the 10G SFP+ fiber uplink on `SW-WW-2B-01` (port `Te1/1/1`) to MDF core switch `CORE-01`; reseat the transceiver if solid amber persists.
4. Console into `SW-WW-2B-01` via serial cable and run `show interface status err-disabled` and `show power inline` to check for PoE overload or spanning-tree loop guard trips.
5. If a single port caused a broadcast storm, shut the offending access port and re-enable uplink recovery.

## Escalation
Page Network Operations immediately if the MDF core fiber link remains down or if switch chassis thermal/POST faults appear.
