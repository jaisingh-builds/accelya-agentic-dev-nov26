# Day 10 prompts

The capstone is evidence work: give the assistant the OUTPUT (traces, query results, snapshots), not the code, and
make it argue from that. Keep every prompt and the answer you used: row 12 of the review asks for them.

## Part A1 - read the trace

> Here is the output of `insights.py trace 30 --run <run>` and `--run <run>-<PNR>` (pasted). Build the hop table of
> `day10/design/m10-trace.template.md` section 1 from it: one row per hop, time, log group, message, correlation_id.
> Use only lines that are in the paste. If a hop has no line, say "missing" and which query would find out why.

## Part A2 - check the books

> Here are the results of queries 11 to 15 for my run and the output of `queues.sh` (pasted). For each, say whether
> it is healthy and why, using the rule in the query's own comment. Compute nothing the output doesn't show. If
> archived differs from decided + DLQ, list what would explain the gap, most likely first.

## Part A3 - explain why the replay held

> Here are `snapshot.py --save before`, the `replay.py` output, `insights.py by_message 5` and `snapshot.py --compare
> before` (pasted). In three sentences: what the replay sent, which step of the decider made it safe (name it as in
> the reference architecture), and one kind of event this replay would NOT leave unchanged, with the reason.

## Part B - review a peer (critical by design)

> You are reviewing another team's capstone against this checklist (paste `m10-readiness-review.template.md`).
> Their evidence: (paste their trace note, query results, snapshot compare, run_tests outputs). Score each row 0-2,
> and score 1 at most where the evidence is a claim, not an output. Then give the three fixes that would most reduce
> the risk of paying the wrong amount or paying twice. Don't praise; don't soften.

## Take-home - your own words first

Write your findings BEFORE asking an assistant. Then:

> Here is an architecture (paste ARCHITECTURE.md) and my findings (paste). What did I miss that could pay a passenger
> twice, pay the wrong amount, or lose a payment silently? Quote the line of the design each point rests on.
