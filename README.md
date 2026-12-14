# telemetry-ingest

Local telemetry pipeline demo. A simulated device publishes MQTT readings over TLS to a Floci-emulated IoT Core topic rule, which routes them to SQS. A Python ingestor validates each message, writes valid readings to a local InfluxDB bucket, and moves malformed messages to a dead-letter queue. A FastAPI query API serves raw readings and Polars-computed summaries, and a provisioned Grafana dashboard visualizes the same bucket.

This is variant B of the original spike. AWS Timestream for LiveAnalytics is only available to existing customers, so the local InfluxDB 2.7 bucket stands in for Timestream for InfluxDB. Floci emulates the IoT Core and SQS side only.

## Architecture

```mermaid
flowchart LR
    SIM["MQTT simulator simulator.py"]
    IOT["Floci IoT Core topic rule"]
    SQS["SQS readings queue"]
    DLQ["SQS dead-letter queue"]
    ING["Ingestor validate and write"]
    INF["InfluxDB bucket telemetry"]
    API["FastAPI query API with Polars"]
    GRAF["Grafana dashboard"]
    SIM -->|"MQTT over TLS"| IOT
    IOT --> SQS
    SQS --> ING
    ING -->|"valid readings"| INF
    ING -->|"malformed messages"| DLQ
    INF --> API
    INF --> GRAF
```

## Quickstart

You need mise and either Podman or Docker.

    mise install
    podman machine start
    mise exec -- uv sync --locked --python-preference system
    mise exec -- podman compose up -d

Docker users can replace the Podman commands with the equivalent `docker compose` commands.

### Provision the local Floci resources

Floci starts empty, so after the first `compose up` create the demo thing, certificate, policy, queues and topic rule once. The dummy credentials and account id belong to Floci only. Wait until the first `aws iot create-thing` call succeeds before continuing, Floci needs a moment after container start.

    export AWS_ACCESS_KEY_ID=test
    export AWS_SECRET_ACCESS_KEY=test
    export AWS_REGION=eu-central-1
    export AWS_ENDPOINT_URL=http://localhost:4566
    aws iot create-thing --thing-name telemetry-ingest-device-1
    CERT_ARN=$(aws iot create-keys-and-certificate --set-as-active --certificate-pem-outfile certs/device.crt.pem --private-key-outfile certs/device.key.pem --query certificateArn --output text)
    curl -s http://localhost:4566/_floci/ca.pem -o certs/floci-ca.pem
    aws iot create-policy --policy-name telemetry-ingest-device --policy-document file://iot/device-policy.json
    aws iot attach-policy --policy-name telemetry-ingest-device --target "$CERT_ARN"
    aws iot attach-thing-principal --thing-name telemetry-ingest-device-1 --principal "$CERT_ARN"
    aws iam create-role --role-name telemetry-ingest-rule-role --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"iot.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
    aws sqs create-queue --queue-name telemetry-ingest-readings
    aws sqs create-queue --queue-name telemetry-ingest-dead-letter
    aws iot create-topic-rule --rule-name telemetry_ingest_to_sqs --topic-rule-payload file://iot/topic-rule.json

Certificates land in `certs/`, which is gitignored. Floci stores its state in the `flocidata` volume, so provisioning survives container restarts. Wiping volumes means repeating this block.

### Run the pipeline

    mise exec -- uv run python -m telemetry_ingest.simulator --count 5 --late-seconds 120
    mise exec -- uv run python -m telemetry_ingest.ingestor --max-messages 10
    mise exec -- uv run uvicorn telemetry_ingest.main:app --port 8000

Endpoints:

- `GET /health` returns `{"status": "ok"}`.
- `GET /readings?device_id=telemetry-ingest-device-1&metric=power_w&minutes=60` returns readings in the window, oldest first.
- `GET /readings/summary` with the same parameters returns count, average, min, max and last value computed with Polars.

Grafana runs at `http://localhost:3000` with the local demo login `admin` / `admin12345`. The dashboard, its InfluxDB datasource and its Flux queries are provisioned from `grafana/`, so a fresh `compose up` recreates it without UI clicks.

## Design decisions

- Duplicates are absorbed by the time-series store. The simulator stamps each reading with `recorded_at`, and the ingestor writes line protocol with that timestamp, the device and metric tags, and the value as the field. Replaying the same reading overwrites the same point instead of double-counting it.
- Malformed messages go to the dead-letter queue with the validation error in message attributes. The original message is deleted only after a successful dead-letter send. Transient write failures keep the message for redelivery and are reported in the `failed` counter, they are never silently dropped or dead-lettered.
- The boto3 SQS client is wrapped behind an `SqsClient` protocol with typed responses. `cast` happens once at the boto3 boundary, the rest of the ingestor works with exact types checked by `ty`.
- The query layer exposes a `ReadingService` protocol. Tests replace the InfluxDB service with a fake through FastAPI dependency overrides, so API tests need no running buckets.
- The InfluxDB CSV response ends with a blank line, which Polars reads as an all-null row. The parser strips the response and filters rows without `_time`; the mocked fixture in `tests/test_query.py` ends with a blank line to lock this regression in.
- All credentials in this repo are local demo defaults for containers on your own machine. Nothing here provisions real AWS resources.

## Costs

As every component runs locally in containers, running this demo costs nothing beyond your machine.

If the same shape were recreated on AWS at demo volume, one reading every 10 seconds is roughly 259,000 messages per month. Per-message charges for IoT Core messaging and SQS requests stay very small at that volume. The real cost drivers would be always-on managed components such as ingestion endpoints, time-series storage and query charges, and dashboard hosting, not the messages themselves. Before provisioning any real resources, create a small budget alarm, for example USD 5 per month, and delete the resources after the spike. See `docs/aws-sandbox.md`.

## Documentation

- [Architecture](docs/architecture.md) covers the pipeline and deployment diagrams, the components and the data flow.
- [Runbook](docs/runbook.md) covers seeding and verifying the pipeline, queue inspection, the dead-letter path and troubleshooting.
- [AWS sandbox](docs/aws-sandbox.md) records the local emulation setup, the variant B boundary and cleanup.

## Checks

    mise exec -- uv run ruff check telemetry_ingest tests
    mise exec -- uv run ruff format --check telemetry_ingest tests
    mise exec -- uv run ty check telemetry_ingest tests
    mise exec -- uv run pytest -q
    mise exec -- hk check --all
    mise exec -- podman compose config --quiet