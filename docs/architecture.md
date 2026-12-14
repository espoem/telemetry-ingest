# Architecture

`telemetry-ingest` moves simulated device readings through a local emulation of the AWS IoT path into a time-series store, then serves them through a query API and a dashboard. Everything runs on one machine: Floci containers emulate IoT Core and SQS, a local InfluxDB bucket stands in for Timestream for InfluxDB, and the simulator, ingestor and API run as host Python processes.

## Pipeline diagram

```mermaid
flowchart LR
    SIM["Simulator simulator.py"]
    RULE["Floci IoT topic rule devices/telemetry-ingest-device-1/telemetry"]
    QUEUE["SQS queue telemetry-ingest-readings"]
    ING["Ingestor ingestor.py"]
    DLQ["SQS dead-letter queue telemetry-ingest-dead-letter"]
    INF["InfluxDB bucket telemetry"]
    API["FastAPI query API main.py"]
    POLARS["Polars summary"]
    GRAF["Grafana dashboard"]
    SIM -->|"MQTT over TLS port 8883"| RULE
    RULE --> QUEUE
    QUEUE --> ING
    ING -->|"valid readings as line protocol"| INF
    ING -->|"malformed messages with error attributes"| DLQ
    INF --> API
    API --> POLARS
    INF --> GRAF
```

## Deployment diagram

```mermaid
flowchart TB
    subgraph Host processes
        SIM2["simulator"]
        ING2["ingestor"]
        API2["uvicorn port 8000"]
    end
    subgraph Compose services
        FLOCI["Floci ports 4566 1883 8883 volume flocidata"]
        INFLUX["InfluxDB port 8086 volume influxdata"]
        GRAF2["Grafana port 3000 volume grafanadata config bind mounts"]
    end
    SIM2 -->|"MQTT TLS"| FLOCI
    ING2 -->|"SQS receive and delete"| FLOCI
    ING2 -->|"HTTP write"| INFLUX
    API2 -->|"Flux query HTTP"| INFLUX
    GRAF2 -->|"Flux query HTTP"| INFLUX
```

## Components

| Component | Location | Responsibility |
| --- | --- | --- |
| Simulator | `telemetry_ingest/simulator.py` | Publishes readings over MQTT with the device certificate from `certs/` |
| Topic rule | `iot/topic-rule.json` | Routes the device topic to the readings queue in Floci |
| Ingestor | `telemetry_ingest/ingestor.py` | Validates SQS messages, writes valid readings to InfluxDB, dead-letters malformed ones |
| Query service | `telemetry_ingest/query.py` | Flux queries against InfluxDB and Polars summaries behind a `ReadingService` protocol |
| Query API | `telemetry_ingest/main.py` | `GET /health`, `GET /readings`, `GET /readings/summary` |
| Dashboard | `grafana/dashboards/telemetry-ingest.json` | Provisioned panels for series, last value, mean and count |

## Data flow notes

- A reading carries `device_id`, `metric`, `value`, `recorded_at` and `idempotency_key`. The ingestor writes it as line protocol with measurement `telemetry_reading`, tags `device_id` and `metric`, field `value`, and the `recorded_at` timestamp.
- Replayed readings overwrite the same point because device, metric and timestamp all match. The store absorbs duplicates instead of counting them twice.
- A message that fails JSON or schema validation is sent to the dead-letter queue with the validation error in message attributes, and only then deleted from the readings queue. A transient InfluxDB write failure keeps the message for redelivery and increments the `failed` counter.
- The query API builds a fixed Flux window from the `minutes` parameter, capped between 1 and 1440. Grafana uses the same 60 minute window in its provisioned queries.
- Floci persists state in the `flocidata` volume in hybrid storage mode, so the thing, certificate, queues and topic rule survive `compose down` runs that keep volumes. Wiping volumes removes them and requires reprovisioning.

## Variant B boundary

Timestream for LiveAnalytics only accepts existing customers, and Floci does not emulate it. The local InfluxDB bucket therefore replaces that part of the original design on purpose. The IoT Core, MQTT and SQS parts keep their real shapes locally, including the TLS device certificate and the scoped device policy in `iot/device-policy.json`.
