-- R4: the run's projected settlement in total: gross issued, approved refunds, projected net, and what waits for a person.
WITH d AS (
  SELECT event_id, ticket_number, decision, cast(refund_amount AS decimal(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY event_id ORDER BY (decision_id = event_id) DESC, decision_id) AS rn
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
), per_ticket AS (
  SELECT d.decision, d.refund_amount, t.fare_amount
  FROM d LEFT JOIN curated_tickets t ON t.ticket_number = d.ticket_number AND t.airline_code = 'AI'
  WHERE d.rn = 1
)
SELECT count(*) AS tickets,
       sum(fare_amount) AS gross_issued,
       sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE cast(0 AS decimal(12,2)) END) AS refunds_approved,
       sum(fare_amount) - sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE cast(0 AS decimal(12,2)) END) AS projected_net,
       count_if(decision = 'MANUAL_REVIEW') AS awaiting_review,
       sum(CASE WHEN decision = 'MANUAL_REVIEW' THEN refund_amount ELSE cast(0 AS decimal(12,2)) END) AS open_refund_amount
FROM per_ticket
