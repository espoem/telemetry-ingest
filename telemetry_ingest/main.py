from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel

from telemetry_ingest.query import (
    InfluxReadingService,
    ReadingService,
    get_query_config,
)

app = FastAPI(title="Telemetry Ingest Query API")


class ReadingOut(BaseModel):
    device_id: str
    metric: str
    value: float
    recorded_at: datetime


class SummaryOut(BaseModel):
    count: int
    average_value: float | None
    min_value: float | None
    max_value: float | None
    last_value: float | None


def get_reading_service() -> ReadingService:
    return InfluxReadingService(get_query_config())


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readings", response_model=list[ReadingOut])
def list_readings(
    device_id: str,
    service: Annotated[ReadingService, Depends(get_reading_service)],
    metric: str = "power_w",
    minutes: Annotated[int, Query(ge=1, le=1440)] = 60,
) -> list[ReadingOut]:
    records = service.list_readings(device_id=device_id, metric=metric, minutes=minutes)
    return [
        ReadingOut(
            device_id=record.device_id,
            metric=record.metric,
            value=record.value,
            recorded_at=record.recorded_at,
        )
        for record in records
    ]


@app.get("/readings/summary", response_model=SummaryOut)
def readings_summary(
    device_id: str,
    service: Annotated[ReadingService, Depends(get_reading_service)],
    metric: str = "power_w",
    minutes: Annotated[int, Query(ge=1, le=1440)] = 60,
) -> SummaryOut:
    summary = service.summary(device_id=device_id, metric=metric, minutes=minutes)
    return SummaryOut(
        count=summary.count,
        average_value=summary.average_value,
        min_value=summary.min_value,
        max_value=summary.max_value,
        last_value=summary.last_value,
    )
