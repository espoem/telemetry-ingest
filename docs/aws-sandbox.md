# AWS sandbox

- Account: personal account linked through Google
- CLI profile: espoem
- Real region: eu-central-1, added to the organization SCP region allowlist next to eu-north-1
- Local AWS context: Floci at http://localhost:4566 for IoT Core and SQS, with dummy credentials and dummy account 000000000000
- Floci state persists in the flocidata volume (hybrid storage mode)
- Resource prefix: telemetry-ingest-

## Variant B: local time-series store

The original spike targeted Timestream for LiveAnalytics. AWS rejected writes with the message that only existing Timestream for LiveAnalytics customers can access the service, so new accounts cannot use it. Floci also does not emulate LiveAnalytics databases or tables. This repo therefore uses a local InfluxDB 2.7 bucket as the stand-in for Timestream for InfluxDB, while Floci covers IoT Core and SQS.

## Costs and cleanup

No billable AWS resources are provisioned by this repo. Before any real deployment, create a budget alarm sized for the spike, for example USD 5 per month with an alert at 80 percent of actual spend, and remove the resources when done.

Local cleanup: stop the stack and delete the volumes to wipe Floci state, InfluxDB data and Grafana state.

    mise exec -- podman compose down -v

The `certs/` directory holds the local device certificate and Floci CA and is gitignored, so it never enters the repository.