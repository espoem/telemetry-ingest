import argparse
import json
import random
import ssl
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import paho.mqtt.client as mqtt_client


def build_readings(
    *,
    thing_name: str,
    count: int,
    seed: int,
    run_id: str,
    late_seconds: int = 0,
    out_of_order: bool = False,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    base = datetime.now(UTC) - timedelta(seconds=late_seconds)
    readings: list[dict[str, Any]] = []
    for index in range(count):
        recorded_at = base + timedelta(seconds=10 * index)
        readings.append(
            {
                "device_id": thing_name,
                "metric": "power_w",
                "value": round(1200.0 + rng.uniform(-50.0, 300.0), 3),
                "recorded_at": recorded_at.isoformat().replace("+00:00", "Z"),
                "idempotency_key": f"{run_id}-{index:04d}",
            }
        )
    if out_of_order:
        rng.shuffle(readings)
    return readings


def publish_readings(
    readings: list[dict[str, Any]],
    *,
    host: str,
    port: int,
    ca_cert: str,
    cert_file: str,
    key_file: str,
    client_id: str,
    duplicate: bool = False,
) -> int:
    topic = f"devices/{client_id}/telemetry"
    client = mqtt_client.Client(
        mqtt_client.CallbackAPIVersion.VERSION2, client_id=client_id
    )
    client.tls_set(
        ca_certs=ca_cert,
        certfile=cert_file,
        keyfile=key_file,
        cert_reqs=ssl.CERT_REQUIRED,
    )
    client.connect(host, port, keepalive=60)
    client.loop_start()
    published = 0
    try:
        for reading in readings:
            payload = json.dumps(reading)
            client.publish(topic, payload, qos=1).wait_for_publish(timeout=10)
            published += 1
            if duplicate:
                client.publish(topic, payload, qos=1).wait_for_publish(timeout=10)
                published += 1
    finally:
        client.loop_stop()
        client.disconnect()
    return published


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish simulated telemetry")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=8883)
    parser.add_argument("--thing", default="telemetry-ingest-device-1")
    parser.add_argument("--ca-cert", default="certs/floci-ca.pem")
    parser.add_argument("--cert-file", default="certs/device.crt.pem")
    parser.add_argument("--key-file", default="certs/device.key.pem")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--late-seconds", type=int, default=0)
    parser.add_argument("--out-of-order", action="store_true")
    parser.add_argument("--duplicate", action="store_true")
    args = parser.parse_args()

    readings = build_readings(
        thing_name=args.thing,
        count=args.count,
        seed=args.seed,
        run_id=uuid.uuid4().hex[:8],
        late_seconds=args.late_seconds,
        out_of_order=args.out_of_order,
    )
    published = publish_readings(
        readings,
        host=args.host,
        port=args.port,
        ca_cert=args.ca_cert,
        cert_file=args.cert_file,
        key_file=args.key_file,
        client_id=args.thing,
        duplicate=args.duplicate,
    )
    print(f"published {published} messages to devices/{args.thing}/telemetry")


if __name__ == "__main__":
    main()
