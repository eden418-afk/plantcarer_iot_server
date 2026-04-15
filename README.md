# Plantcarer IoT

Sistema web local para monitoreo y configuración de múltiples nodos ESP32-S3 de riego automatizado.

## Stack

- Python + Flask
- SQLAlchemy ORM
- SQLite
- Jinja2 + CSS/JS simple
- Sin dependencias frontend pesadas

## Qué incluye

- Dashboard operativo con KPIs, flota prioritaria y alertas críticas
- Inventario de dispositivos y vista de detalle por nodo
- Historial y analítica con filtros por dispositivo, variable y tipo de evento
- Centro de alertas con cierre/confirmación desde la interfaz
- Reporte ejecutivo con vista previa y exportación HTML imprimible
- Configuración remota de umbrales y tiempos con cola pendiente de aplicación
- API local para ingestión de telemetría y lectura/aplicación de configuración
- Seed demo para poblar la base con varios días de datos

## Estructura

```text
app.py
seed.py
requirements.txt
instance/
plantcarer/
  __init__.py
  config.py
  db.py
  models.py
  blueprints/
  services/
  static/
  templates/
```

## Variables y decisiones

- La base SQLite se crea automáticamente al arrancar `flask run`.
- Las marcas de tiempo se almacenan en UTC y se muestran en `America/Mexico_City`.
- Los dispositivos se crean automáticamente al primer `POST /api/v1/telemetry`.
- Los cuatro parámetros remotos alineados con el firmware actual son:
  - `humidity_threshold`
  - `light_threshold`
  - `irrigation_on_ms`
  - `irrigation_wait_ms`

## Ejecución local

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
flask --app app.py run
```

Abre luego:

- `http://127.0.0.1:5000/`

## Poblar datos demo

Opción 1:

```bash
python seed.py
```

Opción 2:

```bash
flask --app app.py seed-demo
```

Esto crea 8 dispositivos demo, telemetría histórica, eventos y alertas.

## Endpoints API

### 1. Ingesta de telemetría

`POST /api/v1/telemetry`

Ejemplo:

```bash
curl -X POST http://127.0.0.1:5000/api/v1/telemetry ^
  -H "Content-Type: application/json" ^
  -d "{\"device_code\":\"STATION_A1_PRO\",\"soil_humidity_pct\":42,\"light_level_pct\":65,\"temperature_c\":24.2,\"relay_on\":false,\"led_on\":true,\"water_level_pct\":null,\"timestamp\":\"2026-05-12T10:30:00\"}"
```

### 2. Leer configuración pendiente

`GET /api/v1/devices/STATION_A1_PRO/config`

```bash
curl http://127.0.0.1:5000/api/v1/devices/STATION_A1_PRO/config
```

### 3. Confirmar aplicación

`POST /api/v1/devices/STATION_A1_PRO/config/applied`

```bash
curl -X POST http://127.0.0.1:5000/api/v1/devices/STATION_A1_PRO/config/applied
```

### 4. Telemetría reciente

`GET /api/v1/devices/STATION_A1_PRO/telemetry/recent?limit=10`

```bash
curl http://127.0.0.1:5000/api/v1/devices/STATION_A1_PRO/telemetry/recent?limit=10
```

### 5. Listado de dispositivos

`GET /api/v1/devices`

```bash
curl http://127.0.0.1:5000/api/v1/devices
```

## Notas de diseño

- Se respetó la dirección visual editorial/técnica de los HTML de referencia.
- La app usa un layout base reutilizable y componentes consistentes entre vistas.
- No se depende de CDNs para estilos o librerías de iconos, lo que ayuda a operar en una red local sin internet.

## TODO razonables

- Exportación PDF dedicada con WeasyPrint o motor equivalente
- Paginación de tablas grandes
- Acciones remotas activas sobre relevador/LED
- Jobs periódicos para chequeo offline fuera del ciclo web
- Alta/edición manual de dispositivos desde UI
