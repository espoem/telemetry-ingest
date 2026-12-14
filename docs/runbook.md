# Runbook

Operational notes for running `telemetry-ingest` locally. For the one-time Floci provisioning commands, follow the Quickstart in the [README](../README.md). This runbook covers daily operation and the failure modes that actually happened while building the demo.

## Start and stop

```bash
podman machine start
mise exec -- uv sync --locked --python-preference system
mise exec -- podman compose up -d
mise exec -- podman compose ps
```

The stack starts three containers: Floci on ports 4566, 1883 and 8883, InfluxDB on 8086 and Grafana on 3000. Simulator, ingestor and API run on the host. Stop everything with `mise exec -- podman compose down`. Volumes keep Floci state, InfluxDB data and Grafana state between runs.

## Seed and verify the pipeline

```bash
mise exec -- uv run python -m telemetry_ingest.simulator --count 5 --late-seconds 120
mise exec -- uv run python -m telemetry_ingest.ingestor --max-messages 10
curl -s 'http://127.0.0.1:8000/readings/summary?device_id=telemetry-ingest-device-1&metric=power_w&minutes=60'
```

Start the API with `mise exec -- uv run uvicorn telemetry_ingest.main:app --port 8000` before the curl. The `--late-seconds 120` flag backdates readings so all five land inside the query window immediately. Without it, simulator timestamps step 10 seconds into the future, so the last points only appear in results once their timestamp arrives.

Grafana at `http://localhost:3000` uses the local demo login `admin` / `admin12345`. The dashboard is provisioned from `grafana/`, so no UI setup is needed.

## Inspect queues

Use the dummy Floci credentials from the README, then:

```bash
QUEUE_URL=$(aws sqs get-queue-url --queue-name telemetry-ingest-readings --query QueueUrl --output text)
DLQ_URL=$(aws sqs get-queue-url --queue-name telemetry-ingest-dead-letter --query QueueUrl --output text)
aws sqs receive-message --queue-url "$DLQ_URL" --wait-time-seconds 5
aws sqs purge-queue --queue-url "$QUEUE_URL"
```

Purging a queue only clears SQS. Points already written stay in InfluxDB until their window expires or the `influxdata` volume is wiped, so counts in the API and Grafana can include earlier batches.

## Exercise the dead-letter path

```bash
aws iot-data publish --topic devices/telemetry-ingest-device-1/telemetry --payload fileb://iot/malformed.txt
mise exec -- uv run python -m telemetry_ingest.ingestor --max-messages 10
```

The ingestor reports `dead_lettered: 1` and the dead-letter queue holds the body `not json`.

## Configuration

| Variable | Default | Used by |
| --- | --- | --- |
| `AWS_ENDPOINT_URL` | `http://localhost:4566` | Ingestor SQS client |
| `AWS_REGION` | `eu-central-1` | Ingestor SQS client |
| `INFLUX_URL` | `http://localhost:8086` | Ingestor and query API |
| `INFLUX_ORG` | `telemetry-ingest` | Ingestor and query API |
| `INFLUX_BUCKET` | `telemetry` | Ingestor and query API |
| `INFLUX_TOKEN` | `telemetry-ingest-local-token` | Ingestor and query API |

## Checks

```bash
mise exec -- uv run ruff check telemetry_ingest tests
mise exec -- uv run ruff format --check telemetry_ingest tests
mise exec -- uv run ty check telemetry_ingest tests
mise exec -- uv run pytest -q
mise exec -- hk check --all
mise exec -- podman compose config --quiet
```

## Reset local state

`mise exec -- podman compose down -v` deletes the `flocidata`, `influxdata` and `grafanadata` volumes. Afterwards Floci starts empty: repeat the provisioning block from the README, which regenerates the certificate and CA under `certs/` and recreates the queues and topic rule.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Connection refused on port 4566 | Floci container is down or still starting | Check `mise exec -- podman compose ps` and `mise exec -- podman compose logs floci`, then retry |
| `Thing not found` right after first start | The create call raced Floci startup and never landed | Wait for Floci to answer, then create the thing and attach the existing certificate principal |
| `Topic rule already exists` | The rule was created by an earlier provisioning attempt | Ignore it and verify with `aws iot get-topic-rule --rule-name telemetry_ingest_to_sqs` |
| Simulator TLS or authorization errors after a volume wipe | Old certificates were signed by the previous Floci CA | Regenerate the certificate and CA with the README provisioning block, then attach the new principal |
| Grafana dashboard missing | The JSON is not under `grafana/dashboards/` or Grafana has not restarted since provisioning changed | Keep the JSON in `grafana/dashboards/` and run `mise exec -- podman compose restart grafana`, then check `/api/search?type=dash-db` |
| Grafana panels show `No data` | No readings in the 60 minute window, or the datasource points at the wrong org or bucket | Seed with `--late-seconds 120` and verify the provisioned datasource in `grafana/provisioning/datasources/influxdb.yaml` |
| API returns an empty readings list | Points fall outside the `minutes` window | Seed with `--late-seconds 120` or raise `minutes` up to 1440 |
| Hand-written InfluxDB query returns no rows | The query call omitted the organization | Add `?org=telemetry-ingest` to `/api/v2/query` |
| Summary count looks one higher than the readings | A blank trailing line in the CSV response became an all-null row | Fixed in the parser by stripping the response and filtering rows without `_time`; keep the regression fixture in `tests/test_query.py` |
