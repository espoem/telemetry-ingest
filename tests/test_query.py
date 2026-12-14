import httpx

from telemetry_ingest.query import InfluxReadingService, QueryConfig, build_flux_query

ANNOTATED_CSV = "\n".join(
    [
        "#group,false,false,false,false,false,false,true,true,true,true",
        "#datatype,string,long,dateTime:RFC3339,dateTime:RFC3339,"
        "dateTime:RFC3339,double,string,string,string,string",
        "#default,_result,,,,,,,",
        ",result,table,_start,_stop,_time,_value,_field,_measurement,device_id,metric",
        ",_result,0,2026-12-13T00:00:00Z,2026-12-13T23:00:00Z,"
        "2026-12-13T10:00:00Z,1500.0,value,telemetry_reading,dev-1,power_w",
        ",_result,0,2026-12-13T00:00:00Z,2026-12-13T23:00:00Z,"
        "2026-12-13T10:10:00Z,1600.0,value,telemetry_reading,dev-1,power_w",
        "",
    ]
)


def test_build_flux_query_contains_filters() -> None:
    flux = build_flux_query("telemetry", "dev-1", "power_w", 60)
    assert 'from(bucket: "telemetry")' in flux
    assert "range(start: -60m)" in flux
    assert 'r.device_id == "dev-1"' in flux
    assert 'r.metric == "power_w"' in flux


def test_service_reads_and_summarizes_mocked_influx() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text=ANNOTATED_CSV)

    service = InfluxReadingService(
        QueryConfig(), transport=httpx.MockTransport(handler)
    )
    records = service.list_readings(device_id="dev-1", metric="power_w", minutes=60)
    summary = service.summary(device_id="dev-1", metric="power_w", minutes=60)

    assert len(records) == 2
    assert records[0].value == 1500.0
    assert summary.count == 2
    assert summary.average_value == 1550.0
    assert summary.last_value == 1600.0
    assert captured
    assert captured[0].url.path == "/api/v2/query"
