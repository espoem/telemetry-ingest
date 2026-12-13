# AWS sandbox

- Account: personal account linked through Google
- CLI profile: espoem
- Real AWS region: eu-central-1, pending an SCP region allowlist change
- Local AWS context: Floci at http://localhost:4566 for IoT Core and SQS
- Budget: telemetry-ingest-spike, USD 5 per month, alert at 80% actual spend
- Resource prefix: telemetry-ingest-

Floci emulates the IoT side locally. It does not emulate Timestream for LiveAnalytics, so the real Timestream database and table are created later in AWS.

Cleanup at the end of the spike: remove IoT things, certificates, policies and rules, delete the SQS queue inputs, delete the Timestream database and table, and verify the budget page shows no running surprise charges.