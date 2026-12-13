import json
from datetime import UTC, datetime

import pytest

from telemetry_ingest.ingestor import parse_message, to_line_protocol


def _body() -> str:
    return json.dumps(
        {
            "device_id": "dev-1",
            "metric": "power_w",
            "value": 1500.0,
            "recorded_at": "2026-12-13T10:00:00Z",
            "idempotency_key": "key-1",
        }
    )


def test_parse_message_reads_fields() -> None:
    reading = parse_message(_body())
    assert reading.device_id == "dev-1"
    assert reading.metric == "power_w"
    assert reading.value == 1500.0
    assert reading.idempotency_key == "key-1"


def test_line_protocol_uses_measurement_tags_and_timestamp() -> None:
    reading = parse_message(_body())
    line = to_line_protocol(reading)
    expected_ts = int(
        datetime(2026, 12, 13, 10, 0, tzinfo=UTC).timestamp() * 1_000_000_000
    )
    assert line.startswith("telemetry_reading,device_id=dev-1,metric=power_w")
    assert line.endswith(str(expected_ts))


def test_parse_message_rejects_invalid_json() -> None:
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_message("not json")


def test_parse_message_rejects_missing_fields() -> None:
    with pytest.raises(ValueError, match="missing fields"):
        parse_message(json.dumps({"device_id": "dev-1"}))
