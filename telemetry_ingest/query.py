import io
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx
import polars as pl


@dataclass(frozen=True)
class QueryConfig:
    influx_url: str = "http://localhost:8086"
    influx_org: str = "telemetry-ingest"
    influx_bucket: str = "telemetry"
    influx_token: str = "telemetry-ingest-local-token"


@dataclass(frozen=True)
class ReadingRecord:
    device_id: str
    metric: str
    value: float
    recorded_at: datetime


@dataclass(frozen=True)
class ReadingSummary:
    count: int
    average_value: float | None
    min_value: float | None
    max_value: float | None
    last_value: float | None


class ReadingService(Protocol):
    def list_readings(
        self, *, device_id: str, metric: str, minutes: int
    ) -> list[ReadingRecord]: ...

    def summary(
        self, *, device_id: str, metric: str, minutes: int
    ) -> ReadingSummary: ...


def get_query_config() -> QueryConfig:
    return QueryConfig(
        influx_url=os.getenv("INFLUX_URL", "http://localhost:8086"),
        influx_org=os.getenv("INFLUX_ORG", "telemetry-ingest"),
        influx_bucket=os.getenv("INFLUX_BUCKET", "telemetry"),
        influx_token=os.getenv("INFLUX_TOKEN", "telemetry-ingest-local-token"),
    )


def _flux_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def build_flux_query(bucket: str, device_id: str, metric: str, minutes: int) -> str:
    lines = [
        f'from(bucket: "{_flux_escape(bucket)}")',
        f"  |> range(start: -{minutes}m)",
        '   |> filter(fn: (r) => r._measurement == "telemetry_reading")',
        '   |> filter(fn: (r) => r._field == "value")',
        f'  |> filter(fn: (r) => r.device_id == "{_flux_escape(device_id)}")',
        f'  |> filter(fn: (r) => r.metric == "{_flux_escape(metric)}")',
    ]
    return "\n".join(lines)


class InfluxReadingService:
    def __init__(
        self, config: QueryConfig, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._config = config
        self._transport = transport

    def _query_dataframe(
        self, *, device_id: str, metric: str, minutes: int
    ) -> pl.DataFrame:
        flux = build_flux_query(self._config.influx_bucket, device_id, metric, minutes)
        with httpx.Client(timeout=10.0, transport=self._transport) as client:
            response = client.post(
                f"{self._config.influx_url}/api/v2/query",
                params={"org": self._config.influx_org},
                json={"query": flux, "type": "flux"},
                headers={
                    "Authorization": f"Token {self._config.influx_token}",
                    "Accept": "application/csv",
                },
            )
        response.raise_for_status()
        if "telemetry_reading" not in response.text:
            return pl.DataFrame()
        parsed = pl.read_csv(io.StringIO(response.text.strip()), comment_prefix="#")
        return (
            parsed.filter(pl.col("_time").is_not_null())
            .with_columns(
                pl.col("_time").str.to_datetime(time_zone="UTC").alias("recorded_at"),
                pl.col("_value").cast(pl.Float64).alias("value"),
            )
            .select("device_id", "metric", "value", "recorded_at")
            .sort("recorded_at")
        )

    def list_readings(
        self, *, device_id: str, metric: str, minutes: int
    ) -> list[ReadingRecord]:
        frame = self._query_dataframe(
            device_id=device_id, metric=metric, minutes=minutes
        )
        if frame.is_empty():
            return []
        records: list[ReadingRecord] = []
        for row in frame.iter_rows(named=True):
            recorded_at = row["recorded_at"]
            if not isinstance(recorded_at, datetime):
                raise ValueError("recorded_at must be a datetime")
            records.append(
                ReadingRecord(
                    device_id=str(row["device_id"]),
                    metric=str(row["metric"]),
                    value=float(row["value"]),
                    recorded_at=recorded_at,
                )
            )
        return records

    def summary(self, *, device_id: str, metric: str, minutes: int) -> ReadingSummary:
        frame = self._query_dataframe(
            device_id=device_id, metric=metric, minutes=minutes
        )
        if frame.is_empty():
            return ReadingSummary(
                count=0,
                average_value=None,
                min_value=None,
                max_value=None,
                last_value=None,
            )
        stats = frame.select(
            pl.len().alias("count"),
            pl.col("value").mean().alias("avg"),
            pl.col("value").min().alias("min"),
            pl.col("value").max().alias("max"),
        ).row(0, named=True)
        last_value = frame.get_column("value").tail(1)[0]
        return ReadingSummary(
            count=int(stats["count"]),
            average_value=float(stats["avg"]) if stats["avg"] is not None else None,
            min_value=float(stats["min"]) if stats["min"] is not None else None,
            max_value=float(stats["max"]) if stats["max"] is not None else None,
            last_value=float(last_value),
        )
