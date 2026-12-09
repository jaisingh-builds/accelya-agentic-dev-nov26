$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$pptx = Join-Path $root 'm10-presentation-chandra.pptx'
$pdf = Join-Path $root 'm10-presentation-chandra.pdf'
foreach ($path in @($pptx, $pdf)) {
    if (Test-Path $path) { throw "Output already exists; choose a new filename before rebuilding: $path" }
}
$navy = 2694678
$white = 16777215
$cyan = 14540219
$muted = 14078389
$gold = 7397375
$panel = 4402975
$app = New-Object -ComObject PowerPoint.Application
$app.Visible = -1
$deck = $app.Presentations.Add(0)
$deck.PageSetup.SlideWidth = 960
$deck.PageSetup.SlideHeight = 540
$deck.Saved = -1

function Add-Text($slide, [string]$text, [single]$x, [single]$y, [single]$width, [single]$height, [single]$size, [int]$color, [bool]$bold = $false) {
    $shape = $slide.Shapes.AddTextbox(1, $x, $y, $width, $height)
    $shape.TextFrame.MarginLeft = 0
    $shape.TextFrame.MarginRight = 0
    $shape.TextFrame.MarginTop = 0
    $shape.TextFrame.MarginBottom = 0
    $shape.TextFrame.WordWrap = -1
    $shape.TextFrame.TextRange.Text = $text
    $shape.TextFrame.TextRange.Font.Name = 'Aptos'
    $shape.TextFrame.TextRange.Font.Size = $size
    $shape.TextFrame.TextRange.Font.Color.RGB = $color
    if ($bold) { $shape.TextFrame.TextRange.Font.Bold = -1 }
    return $shape
}

function Add-Slide([string]$section, [string]$title, [string]$notes) {
    $slide = $deck.Slides.Add($deck.Slides.Count + 1, 12)
    $slide.FollowMasterBackground = 0
    $slide.Background.Fill.Solid()
    $slide.Background.Fill.ForeColor.RGB = $navy
    $null = Add-Text $slide $section.ToUpper() 44 26 865 24 13 $cyan $true
    $null = Add-Text $slide $title 44 65 872 88 31 $white $true
    $null = Add-Text $slide 'CHANDRA  |  DAY 10  |  VERIFIED RUN: chandra-d10-001' 44 503 720 18 10 $muted
    $null = Add-Text $slide ([string]$slide.SlideIndex) 884 500 32 20 12 $muted
    $slide.NotesPage.Shapes.Placeholders.Item(2).TextFrame.TextRange.Text = $notes
    return $slide
}

function Add-Card($slide, [string]$label, [string]$value, [string]$detail, [single]$x, [single]$y, [single]$width = 274) {
    $shape = $slide.Shapes.AddShape(5, $x, $y, $width, 146)
    $shape.Fill.ForeColor.RGB = $panel
    $shape.Line.Visible = 0
    $null = Add-Text $slide $label ($x + 18) ($y + 15) ($width - 36) 27 14 $cyan $true
    $null = Add-Text $slide $value ($x + 18) ($y + 48) ($width - 36) 48 30 $white $true
    $null = Add-Text $slide $detail ($x + 18) ($y + 104) ($width - 36) 34 14 $muted
}

function Add-Point($slide, [string]$text, [single]$y, [single]$size = 24) {
    $null = Add-Text $slide $text 52 $y 850 57 $size $white
}

$s = Add-Slide '01 / Scope / 35 seconds' 'From ticket issue to projected settlement' 'Suggested first-person speaking notes, to be confirmed before delivery. My capstone connects ticket validation, container enrichment and event-driven refund decisions. The demonstration is run chandra-d10-001, recorded on 9 December 2026. Booking data is seeded from shared reference files. Settlement is projected rather than matched against remittance, and this training run made no external payment. The deck records observed results; it does not claim that a presentation, peer approval or refund approval has already happened.'
Add-Card $s 'ISSUED TICKETS' '6' 'Validated and curated' 44 185
Add-Card $s 'REFUND DECISIONS' '6' 'Five scored; one high-value review' 343 185
Add-Card $s 'LIVE REPLAY' 'UNCHANGED' 'Six exact duplicate-skipped outcomes' 642 185
$null = Add-Text $s 'Booking: SEEDED     |     Settlement: PROJECTED     |     No external payment' 48 368 865 62 21 $gold $true
$null = Add-Text $s 'Evidence recorded 09 Dec 2026. AI-assisted draft; delivery and human sign-off pending.' 48 452 865 34 13 $muted

$s = Add-Slide '02 / Architecture / 40 seconds' 'One connected flow, explicit boundaries' 'Module 4 validates a nine-column ticket CSV and writes a balanced manifest before the validated data is copied to Module 5. The existing Fargate task produces curated Parquet. The cancellation API sends events to a FIFO queue, with PNR as the message group. The decider applies deterministic rules and calls the risk model only for eligible approvals. Athena reconciles event identities and computes projected settlement. A MANUAL_REVIEW outcome has a separate human owner. HTTP acceptance alone is not proof of a refund, and model warmup is not proof of scoring: I show the actual decision and inference records.'
Add-Point $s 'Ticket CSV  >  Module 4 validation  >  Module 5 enrichment' 172 24
Add-Point $s 'Cancellation API  >  FIFO by PNR  >  Refund decider' 247 24
Add-Point $s 'Rules + eligible risk score  >  Decision archive  >  Athena' 322 24
$null = Add-Text $s 'Accepted input is not the same as a completed business outcome.' 52 422 850 52 21 $gold $true

$s = Add-Slide '03 / Trace / 45 seconds' 'Follow RW2DUG through the evidence' 'For one example, I followed PNR RW2DUG, ticket 098-7700000186. At 15:13:16 UTC the processor received, validated and processed the batch. The enrichment job finished at 15:13:43. At 15:14:22 the decider logged inference.scored and refund.decided using chandra-d10-001-RW2DUG. There is a deliberately visible limitation: the batch logs describe a file or job, not an independent PNR. I join the PNR through the validated source filename, source_line and run manifest. I do not claim an end-to-end per-ticket batch log that does not exist. The exact groups and recorded UTC times are in the trace note.'
Add-Point $s '15:13:16 UTC   Batch received, validated and processed' 169
Add-Point $s '15:13:43 UTC   Enrichment job finished' 239
Add-Point $s '15:14:22 UTC   Model scored; refund decided' 309
$null = Add-Text $s 'Thin boundary: file/job-level batch logs require source-key and manifest linkage.' 52 409 850 68 20 $gold $true

$s = Add-Slide '04 / Reconciliation / 50 seconds' 'Match identities first. Then reconcile money.' 'All five Athena queries succeeded. Reconciliation returned precisely the six event IDs in the run manifest, rather than merely a matching count. The over-refund query returned zero findings, and all six curated tickets were present without duplicates. The INR totals were 104924.48 gross fare, 11328.93 approved refunds and 93595.55 projected net. One high-value review remains open. The unresolved-ticket count is zero because the tickets matched, not because the human review is complete. Only approved refunds are deducted. For RW2DUG, the fare was 2710.50, approved refund 2032.88 and projected net 677.62.'
Add-Card $s 'GROSS FARE / INR' '104,924.48' 'Six curated tickets' 44 172
Add-Card $s 'APPROVED REFUNDS / INR' '11,328.93' 'Zero over-refund findings' 343 172
Add-Card $s 'PROJECTED NET / INR' '93,595.55' 'Not remittance-matched' 642 172
Add-Point $s '6/6 event IDs OK  |  0 missing/duplicate curated tickets' 350 23
$null = Add-Text $s 'One OPEN_REVIEW is still unpaid and requires an authorized human decision.' 52 424 850 49 20 $gold $true

$s = Add-Slide '05 / Replay / 45 seconds' 'A second delivery did not become a second refund' 'The local golden test passed 3 of 3 for fresh-state determinism. Live replay tests a different claim: sending the archived events again into the existing state. Replay 86bba7dd kept the original bodies and PNR message groups and used fresh deduplication IDs. All six exact event IDs were observed as refund.duplicate_skipped. After 180-second before and after settling windows, the full idempotency table, ticket table and decision-record fingerprints were unchanged, with six records in each. Athena then showed two archived deliveries and one decision publication per event. The archive intentionally grows; it is excluded from the unchanged-state assertion. This is evidence for this run, not an unlimited guarantee beyond retention.'
Add-Card $s 'REPLAY OUTCOMES' '6 / 6' 'Every expected event observed' 44 176
Add-Card $s 'DURABLE STATE' '6 > 6' 'Same full hashes in all three stores' 343 176
Add-Card $s 'DECISIONS / EVENT' '1' 'Two archive receipts after replay' 642 176
$null = Add-Text $s 'Local determinism: fresh state. Live idempotency: existing state. Separate claims.' 52 378 850 70 22 $gold $true

$s = Add-Slide '06 / Readiness / 50 seconds' 'Successful lab evidence is not production sign-off' 'At the end of the recorded run, all three deployed m8 alarms were OK, and the source queue and both DLQs were empty. Across the processor, enrichment task and decider, all 64 sampled application log lines conformed to the logging contract. Day 10 does not deploy an m9 dashboard. The current estate has not been subjected to a fresh poison-message or model-timeout drill in this pass, and IAM and cost review remain incomplete. My production priorities are actual booking-event integration, payment and remittance reconciliation, and an authenticated, audited review-resolution workflow. These are proposals for review, not commitments already approved by a trainer.'
Add-Point $s 'Observed: 3 alarms OK; source queue and both DLQs empty' 166 23
Add-Point $s 'Observed: 64 application log lines, all conformant' 231 23
Add-Point $s 'Next: booking events, remittance, safe human-review resolution' 296 23
$null = Add-Text $s 'Still needed: current failure drills, IAM/cost evidence and independent sign-off.' 52 399 850 72 21 $gold $true

$s = Add-Slide '07 / Human decisions / 35 seconds' 'The next hand-off is to people' 'The human hand-off has five parts. I need to deliver this walkthrough, receive independent peer scoring, capture actual trainer critique, assign an authorized reviewer to the high-value case, and finish my own take-home and AI-use reflection. The open review is ZX3RX5 under R-HIGHVALUE; its notification was observed without deletion. The capstone does not implement an approval or payment workflow, so recording a decision in a document does not change AWS state or move funds. I would like the reviewers to identify the top three blockers and distinguish course-completion evidence from production readiness. Actual scores, comments, decisions and signatures remain for the responsible people.'
Add-Point $s 'Present  >  Independent peer review  >  Trainer critique' 170 25
Add-Point $s 'Assign R-HIGHVALUE owner; record an authorized disposition' 246 23
Add-Point $s 'Complete personal AI-use reflection and take-home review' 322 23
$null = Add-Text $s 'Question for the circle: which three gaps should be addressed first, and why?' 52 414 850 60 21 $gold $true

$s = Add-Slide 'Appendix / Evidence and reviewer hand-off' 'What to open during questions' 'This appendix is outside the five-minute core. The trace note contains the recorded CloudWatch groups and UTC times, all five Athena query IDs, the six expected event identities and full replay hashes. The human review pack contains proposed peer-review comments, trainer questions, an unfilled high-value review record and a personal reflection draft. The existing course checklist remains the scoring standard. Reviewers should inspect the actual branch and evidence independently. The Day 10 scripts remain uncommitted; the deployed decider version is 4a58ca6. No independent approval, current cloud-health claim, cleanup or submission is implied by the deck.'
Add-Point $s 'm10-trace-chandra.md: timestamps, query IDs and full replay hashes' 165 21
Add-Point $s 'm10-human-review-pack-chandra.md: all five human hand-offs' 233 21
Add-Point $s 'm10-review-chandra.md + m10-backlog-chandra.md: provisional drafts' 301 21
$null = Add-Text $s 'Source: day10/design/ and day10/reviews/. No credentials or API keys in this deck.' 52 414 850 60 18 $muted

$deck.SaveAs($pptx, 24)
$deck.SaveAs($pdf, 32)
foreach ($number in @(1, 4, 7)) {
    $deck.Slides.Item($number).Export((Join-Path $root "m10-preview-$number.png"), 'PNG', 1600, 900)
}
$count = $deck.Slides.Count
$deck.Close()
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($deck)
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
Write-Output "Created $count slides with speaker notes: $pptx"
Write-Output "Created PDF: $pdf"
Write-Output 'Created preview PNGs for slides 1, 4 and 7. Existing PowerPoint windows were not closed.'
