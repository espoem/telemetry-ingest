from datetime import UTC, datetime

from fastapi.testclient import TestClient

from telemetry_ingest.main import app, get_reading_service
from telemetry_ingest.query import ReadingRecord, ReadingSummary


class FakeService:
    def list_readings(
        self, *, device_id: str, metric: str, minutes: int
    ) -> list[ReadingRecord]:
        return [
            ReadingRecord(
                device_id=device_id,
                metric=metric,
                value=1500.0,
                recorded_at=datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
            )
        ]

    def summary(self, *, device_id: str, metric: str, minutes: int) -> ReadingSummary:
        return ReadingSummary(
            count=1,
            average_value=1500.0,
            min_value=1500.0,
            max_value=1500.0,
            last_value=1500.0,
        )


def test_readings_endpoints() -> None:
    app.dependency_overrides[get_reading_service] = FakeService
    try:
        client = TestClient(app)
        readings = client.get(
            "/readings", params={"device_id": "dev-1", "metric": "power_w"}
        )
        assert readings.status_code == 200
        assert readings.json()[0]["value"] == 1500.0

        summary = client.get(
            "/readings/summary", params={"device_id": "dev-1", "metric": "power_w"}
        )
        assert summary.status_code == 200
        assert summary.json()["count"] == 1
    finally:
        app.dependency_overrides.clear()
