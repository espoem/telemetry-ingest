import argparse
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, TypedDict, cast

import boto3
import httpx


@dataclass(frozen=True)
class Reading:
    device_id: str
    metric: str
    value: float
    recorded_at: datetime
    idempotency_key: str


@dataclass(frozen=True)
class IngestorConfig:
    queue_name: str = "telemetry-ingest-readings"
    dead_letter_queue_name: str = "telemetry-ingest-dead-letter"
    aws_endpoint_url: str = "http://localhost:4566"
    aws_region: str = "eu-central-1"
    influx_url: str = "http://localhost:8086"
    influx_org: str = "telemetry-ingest"
    influx_bucket: str = "telemetry"
    influx_token: str = "telemetry-ingest-local-token"


def parse_message(body: str) -> Reading:
    try:
        data: object = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError("message is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("message must be a JSON object")
    payload = cast("dict[str, object]", data)
    required = {"device_id", "metric", "value", "recorded_at", "idempotency_key"}
    missing = required.difference(payload)
    if missing:
        raise ValueError(f"missing fields: {sorted(missing)}")
    device_id = payload["device_id"]
    metric = payload["metric"]
    idempotency_key = payload["idempotency_key"]
    if not isinstance(device_id, str) or not device_id:
        raise ValueError("device_id must be a non-empty string")
    if not isinstance(metric, str) or not metric:
        raise ValueError("metric must be a non-empty string")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise ValueError("idempotency_key must be a non-empty string")
    value = payload["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("value must be a number")
    recorded_raw = payload["recorded_at"]
    if not isinstance(recorded_raw, str):
        raise ValueError("recorded_at must be a string")
    try:
        recorded_at = datetime.fromisoformat(recorded_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("recorded_at must be ISO8601") from exc
    if recorded_at.tzinfo is None:
        recorded_at = recorded_at.replace(tzinfo=UTC)
    return Reading(
        device_id=device_id,
        metric=metric,
        value=float(value),
        recorded_at=recorded_at.astimezone(UTC),
        idempotency_key=idempotency_key,
    )


def _escape_tag(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(",", "\\,")
        .replace(" ", "\\ ")
        .replace("=", "\\=")
    )


def to_line_protocol(reading: Reading) -> str:
    timestamp_ns = int(reading.recorded_at.timestamp() * 1_000_000_000)
    return (
        "telemetry_reading"
        f",device_id={_escape_tag(reading.device_id)}"
        f",metric={_escape_tag(reading.metric)}"
        f" value={reading.value!r} {timestamp_ns}"
    )


class Ingestor:
    def __init__(
        self, config: IngestorConfig, sqs_client: SqsClient, http_client: httpx.Client
    ) -> None:
        self._config = config
        self._sqs = sqs_client
        self._http = http_client
        self._queue_url = sqs_client.get_queue_url(QueueName=config.queue_name)[
            "QueueUrl"
        ]
        try:
            self._dead_letter_url: str | None = sqs_client.get_queue_url(
                QueueName=config.dead_letter_queue_name
            )["QueueUrl"]
        except Exception:
            self._dead_letter_url = None

    def _write_point(self, line: str) -> None:
        response = self._http.post(
            f"{self._config.influx_url}/api/v2/write",
            params={
                "org": self._config.influx_org,
                "bucket": self._config.influx_bucket,
                "precision": "ns",
            },
            content=line,
            headers={"Authorization": f"Token {self._config.influx_token}"},
        )
        response.raise_for_status()

    def _dead_letter(self, body: str, reason: str) -> None:
        if self._dead_letter_url is None:
            return
        self._sqs.send_message(
            QueueUrl=self._dead_letter_url,
            MessageBody=body,
            MessageAttributes={"reason": {"DataType": "String", "StringValue": reason}},
        )

    def poll_once(self, max_messages: int = 10) -> dict[str, int]:
        stats = {"received": 0, "written": 0, "dead_lettered": 0, "failed": 0}
        response = self._sqs.receive_message(
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=5,
        )
        messages = response.get("Messages", [])
        stats["received"] = len(messages)
        for message in messages:
            body = message["Body"]
            try:
                reading = parse_message(body)
            except ValueError as exc:
                self._dead_letter(body, str(exc))
                stats["dead_lettered"] += 1
            else:
                try:
                    self._write_point(to_line_protocol(reading))
                except httpx.HTTPError:
                    stats["failed"] += 1
                    continue
                stats["written"] += 1
            self._sqs.delete_message(
                QueueUrl=self._queue_url,
                ReceiptHandle=message["ReceiptHandle"],
            )
        return stats


class QueueUrlResponse(TypedDict):
    QueueUrl: str


class SqsMessage(TypedDict):
    Body: str
    ReceiptHandle: str


class ReceiveMessageResponse(TypedDict, total=False):
    Messages: list[SqsMessage]


class MessageAttributeValue(TypedDict):
    DataType: str
    StringValue: str


class SendMessageResponse(TypedDict, total=False):
    MessageId: str


class SqsClient(Protocol):
    def get_queue_url(self, *, QueueName: str) -> QueueUrlResponse: ...

    def receive_message(
        self, *, QueueUrl: str, MaxNumberOfMessages: int, WaitTimeSeconds: int
    ) -> ReceiveMessageResponse: ...

    def send_message(
        self,
        *,
        QueueUrl: str,
        MessageBody: str,
        MessageAttributes: dict[str, MessageAttributeValue],
    ) -> SendMessageResponse: ...

    def delete_message(
        self, *, QueueUrl: str, ReceiptHandle: str
    ) -> dict[str, object]: ...


def build_ingestor(config: IngestorConfig) -> Ingestor:
    sqs_client = cast(
        SqsClient,
        boto3.client(
            "sqs",
            endpoint_url=config.aws_endpoint_url,
            region_name=config.aws_region,
        ),
    )
    return Ingestor(config, sqs_client, httpx.Client(timeout=10.0))


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest SQS readings to InfluxDB")
    parser.add_argument("--max-messages", type=int, default=10)
    args = parser.parse_args()
    config = IngestorConfig(
        aws_endpoint_url=os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566"),
        influx_token=os.getenv("INFLUX_TOKEN", "telemetry-ingest-local-token"),
    )
    stats = build_ingestor(config).poll_once(max_messages=args.max_messages)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
