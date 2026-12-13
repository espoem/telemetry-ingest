from datetime import UTC, datetime

from telemetry_ingest.simulator import build_readings


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_build_readings_has_unique_keys() -> None:
    readings = build_readings(thing_name="dev-1", count=5, seed=42, run_id="testrun")
    assert len(readings) == 5
    assert len({item["idempotency_key"] for item in readings}) == 5
    assert all(item["device_id"] == "dev-1" for item in readings)


def test_out_of_order_keeps_same_readings() -> None:
    ordered = build_readings(thing_name="dev-1", count=5, seed=42, run_id="testrun")
    shuffled = build_readings(
        thing_name="dev-1",
        count=5,
        seed=42,
        run_id="testrun",
        out_of_order=True,
    )
    assert {item["idempotency_key"] for item in shuffled} == {
        item["idempotency_key"] for item in ordered
    }
    stamps = [_parse(item["recorded_at"]) for item in shuffled]
    assert stamps != sorted(stamps)


def test_late_readings_are_in_the_past() -> None:
    readings = build_readings(
        thing_name="dev-1",
        count=2,
        seed=42,
        run_id="testrun",
        late_seconds=7200,
    )
    now = datetime.now(UTC)
    assert all(_parse(item["recorded_at"]) < now for item in readings)
