from __future__ import annotations

import math
import random
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, DeviceConfig, Event, Telemetry
from plantcarer.services.devices import mark_config_applied, update_device_config
from plantcarer.services.telemetry import ingest_telemetry, sweep_offline_devices
from plantcarer.utils import utcnow


DEVICE_PRESETS = [
    ("STATION_A1_PRO", "Invernadero A-1", "Cluster Norte", "Ala Norte"),
    ("STATION_B2_GROW", "Invernadero B-2", "Cluster Norte", "Ala Este"),
    ("STATION_C3_LAB", "Arboretum C", "Cluster Centro", "Zona C"),
    ("NODE_DELTA_04", "Huerto Delta", "Cluster Sur", "Parcela 4"),
    ("NODE_ECHO_05", "Semillero Echo", "Cluster Sur", "Parcela 5"),
    ("NODE_FOXTROT_06", "Vivero Foxtrot", "Cluster Centro", "Módulo 2"),
    ("NODE_GAMMA_07", "Lote Gamma", "Cluster Norte", "Borde Oeste"),
    ("NODE_HELIX_08", "Jardín Helix", "Cluster Centro", "Sector Experimental"),
]


def reset_demo_data(session: Session) -> None:
    for model in (Event, Alert, Telemetry, DeviceConfig, Device):
        session.execute(delete(model))
    session.commit()


def seed_demo_data(session: Session, *, reset: bool = False, device_count: int = 8) -> None:
    random.seed(42)
    if reset:
        reset_demo_data(session)

    now = utcnow()
    presets = DEVICE_PRESETS[: max(1, min(device_count, len(DEVICE_PRESETS)))]
    for index, (code, zone, cluster, location) in enumerate(presets):
        humidity_threshold = 28 + (index % 4) * 4
        light_threshold = 18 + (index % 3) * 8
        irrigation_on_ms = 2500 + index * 450
        irrigation_wait_ms = 4000 + index * 750

        for step in range(42, 0, -1):
            timestamp = now - timedelta(hours=step * 4)
            hour = timestamp.hour
            light_pct = max(4, min(100, int(15 + (math.sin((hour / 24) * math.pi) * 70))))
            temperature = 18 + math.sin((hour / 24) * math.pi) * 9 + random.uniform(-1.2, 1.2)
            humidity = 62 - (step % 7) * 4 - index * 1.7 + random.uniform(-3.5, 3.5)
            water_level = 75 - ((42 - step) * (1.4 + index * 0.04)) + random.uniform(-2, 2)
            relay_on = humidity < humidity_threshold and hour in {5, 6, 12, 18, 19}
            led_on = light_pct < light_threshold
            if relay_on:
                humidity += 8
            payload = {
                "device_code": code,
                "soil_humidity_pct": round(max(8, min(92, humidity)), 1),
                "light_level_pct": round(light_pct, 1),
                "light_level_lux": round(light_pct * 18.5, 1),
                "temperature_c": round(temperature, 1),
                "relay_on": relay_on,
                "led_on": led_on,
                "water_level_pct": round(max(5, min(100, water_level)), 1),
                "battery_pct": round(max(38, 98 - step * 0.3 - index * 1.4), 1),
                "firmware_version": f"v1.2.{index}",
                "timestamp": timestamp.isoformat(),
            }
            result = ingest_telemetry(
                session,
                payload,
                offline_after_minutes=10,
                temp_high_threshold_c=31.5,
                water_low_threshold_pct=15,
            )
            device = session.execute(select(Device).where(Device.device_code == result["device_code"])).scalar_one()
            device.zone = zone
            device.cluster = cluster
            device.location = location
            device.name = zone
            device.notes = (
                "Nodo ESP32-S3 con OLED SSD1306, sensor de humedad analógico, LDR/LM358, DS18B20, "
                "relevador S9013 y LED de iluminación."
            )

        update_device_config(
            session,
            code,
            {
                "humidity_threshold": humidity_threshold,
                "light_threshold": light_threshold,
                "irrigation_on_ms": irrigation_on_ms,
                "irrigation_wait_ms": irrigation_wait_ms,
            },
        )
        if index >= 2:
            mark_config_applied(session, code)

    critical_payloads = [
        {
            "device_code": "STATION_B2_GROW",
            "soil_humidity_pct": 18,
            "light_level_pct": 62,
            "light_level_lux": 1147,
            "temperature_c": 29.1,
            "relay_on": False,
            "led_on": False,
            "water_level_pct": 7,
            "timestamp": now.isoformat(),
        },
        {
            "device_code": "STATION_A1_PRO",
            "soil_humidity_pct": 42,
            "light_level_pct": 18,
            "light_level_lux": 360,
            "temperature_c": 32.8,
            "relay_on": True,
            "led_on": True,
            "water_level_pct": 54,
            "timestamp": now.isoformat(),
        },
        {
            "device_code": "STATION_C3_LAB",
            "soil_humidity_pct": 55,
            "light_level_pct": 35,
            "light_level_lux": 640,
            "temperature_c": 22.0,
            "relay_on": False,
            "led_on": False,
            "water_level_pct": 91,
            "timestamp": (now - timedelta(minutes=24)).isoformat(),
        },
    ]
    for payload in critical_payloads:
        ingest_telemetry(
            session,
            payload,
            offline_after_minutes=10,
            temp_high_threshold_c=31.5,
            water_low_threshold_pct=15,
        )

    sweep_offline_devices(session, offline_after_minutes=10)
    session.commit()
