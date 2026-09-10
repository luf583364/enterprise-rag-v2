# StandardReportDefinitionV1

`standard-report-definition.v1` is an immutable, organization-owned standard-report definition revision. It pins one `report-profile.v1` artifact, one `report-template.v1` artifact, locale, timezone, currency, and report family.

The lifecycle is `draft`, `published`, or `retired`. Only a `published` revision is eligible for scheduling. Publishing or retiring creates a new immutable revision; revisions after the first must identify the immediately preceding revision through `supersedes`.

The contract contains presentation and governed-profile identity only. It contains no SQL, physical source identifier, credentials, recipient list, runtime grant, or schedule expression.

The application must resolve the referenced profile and template and recheck their publication state before use. A definition reference alone never grants data access.
