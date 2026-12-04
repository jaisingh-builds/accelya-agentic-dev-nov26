#!/usr/bin/env bash
# Lab 3 recovery: how many messages are left in the events queue, its DLQ and the batch processor's DLQ.
#   bash day9/scripts/queues.sh            (after source day9/scripts/env.sh <your-id>)
# Every non-zero count needs a disposition in your incident note (redrive, re-copy, delete ONE verified message, or a person).
: "${Q:?source day9/scripts/env.sh <your-id> first}"
U4=$(aws sqs get-queue-url --queue-name "$DLQ4" --query QueueUrl --output text)
for u in "$Q" "$DLQ" "$U4"; do
  set -- $(aws sqs get-queue-attributes --queue-url "$u" \
      --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible \
      --query 'Attributes.[ApproximateNumberOfMessages,ApproximateNumberOfMessagesNotVisible]' --output text)
  printf "  %-48s visible %-4s in flight %s\n" "${u##*/}" "$1" "$2"
done
echo "In flight > 0: a held record becomes visible again after the 180 s visibility timeout and is retried."
