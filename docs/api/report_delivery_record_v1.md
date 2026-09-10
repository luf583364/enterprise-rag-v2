# ReportDeliveryRecordV1

`report-delivery-record.v1` is an immutable in-app delivery effect for one report run, recipient, channel, and recipient-list revision. V1 supports only the `in_app` channel.

Delivery states are `queued`, `delivered`, `failed`, and `skipped`. `opened_at` may be recorded only after successful delivery and means that the authorized secure link was opened; it is not a read acknowledgement. Snapshot quality remains `complete` or `limited` and is carried independently from delivery status.

The record pins the `report-run.v1`, `report-snapshot.v4`, and `report-recipient-revision.v1` references. The delivery service must re-authorize the recipient and exact report scope both before delivery and when the link is opened. A recipient relation or report ID alone is never sufficient authorization.
