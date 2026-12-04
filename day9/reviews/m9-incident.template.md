# Lab 3 · Incident note

Learner: `<id>`  ·  Incident code: `<code>`  ·  Injected at (UTC): `<from incident.py status>`  ·  Run id: `<$L-d9-0NN>`

Write this BEFORE `incident.py reveal`. Evidence = an alarm name and its time (a lead, lined up with the logs), a metric value, or a log line from
`insights.py` / `ops_inbox.py`. Nothing from reading code or configuration.

**Line 1 - what broke, at which boundary** (`source -> target`, as in the reference architecture):

**Line 2 - the evidence** (the first alarm that fired and when; the log line or metric that confirms it):

| Question | Answer |
|---|---|
| First signal you saw (alarm, dashboard widget or log line) and its time | |
| Time from inject to that first signal | |
| Which alarm SHOULD have fired first and didn't, if any | |
| Customer impact while it lasted (which refunds were late or held, and why none were wrongly paid) | |
| Recovery: the fresh run (`$L-d9-003`) traced end to end (paste one line per component) | |
| Recovery: `queues.sh` counts, and the disposition of every failed item (redrive / re-copy / delete one verified message / a person decides) | |
| Alarms: state at the end, and when each cleared (they clear on their own windows) | |

**After the reveal - was my boundary right?** (yes / no, and what misled me):

**One change to an alarm or the dashboard that would have made this faster:**
