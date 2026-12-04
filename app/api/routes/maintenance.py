from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.database.models import SensorMaintenance, MaintenanceLog
from app.schemas.maintenance import (
    MaintenanceInterventionCreate,
    MaintenanceLogOut,
    SensorMaintenanceOut,
    SensorMaintenanceUpdate,
)

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])

DEFAULT_SENSORS = [
    {
        "sensor_id": "temperatura",
        "nombre": "Temperatura Ambiente",
        "modelo": "Sensor Digital DHT22",
        "tipo_sensor": "Termistor NTC de precisión",
        "esp_origen": "ESP32-01",
        "fase": "Fase 01: Pre-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 36,
        "horas_operativas": 720.0,
        "salud_porcentaje": 98,
        "frecuencia_mant_dias": 180,
        "proximo_mantenimiento": "En 180 días (Inspección)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "humedad",
        "nombre": "Humedad Relativa",
        "modelo": "Sensor Digital DHT22",
        "tipo_sensor": "Polímero capacitivo",
        "esp_origen": "ESP32-01",
        "fase": "Fase 01: Pre-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 36,
        "horas_operativas": 720.0,
        "salud_porcentaje": 98,
        "frecuencia_mant_dias": 180,
        "proximo_mantenimiento": "En 180 días (Inspección)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "agua",
        "nombre": "Nivel / Lluvia Bofedal",
        "modelo": "Rain Drop Sensor",
        "tipo_sensor": "Pistas conductoras doradas",
        "esp_origen": "ESP32-01",
        "fase": "Fase 01: Pre-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 24,
        "horas_operativas": 720.0,
        "salud_porcentaje": 94,
        "frecuencia_mant_dias": 90,
        "proximo_mantenimiento": "En 90 días (Limpieza de pistas)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "suelo",
        "nombre": "Humedad Suelo Bofedal",
        "modelo": "Capacitive Moisture",
        "tipo_sensor": "Capacitivo anticorrosión V1.2",
        "esp_origen": "ESP32-01",
        "fase": "Fase 01: Pre-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 24,
        "horas_operativas": 720.0,
        "salud_porcentaje": 95,
        "frecuencia_mant_dias": 90,
        "proximo_mantenimiento": "En 90 días (Inspección)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "tds",
        "nombre": "Pureza del Agua (TDS)",
        "modelo": "TDS Meter V1.0",
        "tipo_sensor": "Sonda de conductividad eléctrica",
        "esp_origen": "ESP32-01",
        "fase": "Fase 02: Filtrado Principal",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 24,
        "horas_operativas": 720.0,
        "salud_porcentaje": 96,
        "frecuencia_mant_dias": 60,
        "proximo_mantenimiento": "En 60 días (Calibración)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "turbidez",
        "nombre": "Nivel de Turbidez",
        "modelo": "Turbidity Sensor AO/DO",
        "tipo_sensor": "Óptico Infrarrojo Disperso",
        "esp_origen": "ESP32-02",
        "fase": "Fase 02: Filtrado Principal",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 18,
        "horas_operativas": 720.0,
        "salud_porcentaje": 91,
        "frecuencia_mant_dias": 30,
        "proximo_mantenimiento": "En 30 días (Limpieza óptica)",
        "estado_fisico": "calibracion_proxima",
    },
    {
        "sensor_id": "ph",
        "nombre": "Nivel de pH del Agua",
        "modelo": "Sensor Analógico pH-4502C",
        "tipo_sensor": "Electrodo combinado de vidrio",
        "esp_origen": "ESP32-02",
        "fase": "Fase 02: Filtrado Principal",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 12,
        "horas_operativas": 720.0,
        "salud_porcentaje": 88,
        "frecuencia_mant_dias": 25,
        "proximo_mantenimiento": "En 25 días (Solución Buffer pH 7/4)",
        "estado_fisico": "calibracion_proxima",
    },
    {
        "sensor_id": "caudal",
        "nombre": "Caudal de Flujo",
        "modelo": "YF-S201 Water Flow",
        "tipo_sensor": "Efecto Hall turbina magnética",
        "esp_origen": "ESP32-02",
        "fase": "Fase 02: Filtrado Principal",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 36,
        "horas_operativas": 720.0,
        "salud_porcentaje": 95,
        "frecuencia_mant_dias": 120,
        "proximo_mantenimiento": "En 120 días (Inspección rotor)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "presion",
        "nombre": "Presión Atmosférica",
        "modelo": "Sensor Barométrico BMP280",
        "tipo_sensor": "Piezorresistivo MEMS I2C",
        "esp_origen": "ESP32-03",
        "fase": "Fase 03: Post-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 48,
        "horas_operativas": 720.0,
        "salud_porcentaje": 99,
        "frecuencia_mant_dias": 365,
        "proximo_mantenimiento": "En 365 días",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "aire",
        "nombre": "Intensidad Luz Solar UV",
        "modelo": "CJMCU GUVA-S12SD",
        "tipo_sensor": "Fotodiodo UV Schottky GaN",
        "esp_origen": "ESP32-03",
        "fase": "Fase 03: Post-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 36,
        "horas_operativas": 720.0,
        "salud_porcentaje": 97,
        "frecuencia_mant_dias": 180,
        "proximo_mantenimiento": "En 180 días (Limpieza fotodiodo)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "sedimento",
        "nombre": "Calidad de Aire / Sedimento",
        "modelo": "Sensor MQ135",
        "tipo_sensor": "Semiconductor SnO2 calentado",
        "esp_origen": "ESP32-03",
        "fase": "Fase 03: Post-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 18,
        "horas_operativas": 720.0,
        "salud_porcentaje": 92,
        "frecuencia_mant_dias": 60,
        "proximo_mantenimiento": "En 60 días (Precalentamiento)",
        "estado_fisico": "operativo",
    },
    {
        "sensor_id": "temp_liquido",
        "nombre": "Temperatura Líquido",
        "modelo": "Termistor NTC 10K",
        "tipo_sensor": "Termistor NTC blindado IP68",
        "esp_origen": "ESP32-03",
        "fase": "Fase 03: Post-Filtración",
        "fecha_instalacion": "14/10/2026",
        "vida_util_meses": 36,
        "horas_operativas": 720.0,
        "salud_porcentaje": 98,
        "frecuencia_mant_dias": 180,
        "proximo_mantenimiento": "En 180 días",
        "estado_fisico": "operativo",
    },
]


def seed_sensors_if_empty(db: Session) -> None:
    count = db.query(SensorMaintenance).count()
    if count == 0:
        for item in DEFAULT_SENSORS:
            db.add(SensorMaintenance(**item))
        db.commit()


@router.get("/sensors", response_model=List[SensorMaintenanceOut])
def list_sensors(db: Session = Depends(get_db)):
    seed_sensors_if_empty(db)
    return db.query(SensorMaintenance).order_by(SensorMaintenance.id.asc()).all()


@router.post("/interventions", response_model=MaintenanceLogOut)
def register_intervention(payload: MaintenanceInterventionCreate, db: Session = Depends(get_db)):
    seed_sensors_if_empty(db)
    sensor = db.query(SensorMaintenance).filter(SensorMaintenance.sensor_id == payload.sensor_id).first()
    if not sensor:
        raise HTTPException(status_code=404, detail=f"Sensor '{payload.sensor_id}' no encontrado")

    salud_anterior = sensor.salud_porcentaje
    ahora = datetime.now(timezone.utc)
    fecha_str = ahora.strftime("%d/%m/%Y")

    accion = payload.tipo_accion.strip()
    if payload.salud_nueva is not None:
        salud_nueva = payload.salud_nueva
    elif accion in ("Calibración", "Reemplazo", "Limpieza"):
        salud_nueva = 100
    else:
        salud_nueva = min(100, max(salud_anterior, 95))

    sensor.salud_porcentaje = salud_nueva
    sensor.ultima_calibracion = ahora
    sensor.estado_fisico = "operativo" if salud_nueva >= 85 else "en_revision"
    sensor.observaciones = payload.nota or f"{accion} realizada el {fecha_str}"

    if accion == "Reemplazo":
        sensor.horas_operativas = 0.0
        sensor.fecha_instalacion = fecha_str
        sensor.proximo_mantenimiento = f"En {sensor.frecuencia_mant_dias} días (Sensor nuevo)"
    elif accion in ("Calibración", "Limpieza"):
        sensor.proximo_mantenimiento = f"En {sensor.frecuencia_mant_dias} días ({accion} {fecha_str})"

    log = MaintenanceLog(
        sensor_id=sensor.sensor_id,
        sensor_nombre=sensor.nombre,
        tipo_accion=accion,
        tecnico=payload.tecnico or "mantenimiento",
        nota=payload.nota or f"{accion} completada correctamente",
        salud_anterior=salud_anterior,
        salud_nueva=salud_nueva,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


@router.patch("/sensors/{sensor_id}", response_model=SensorMaintenanceOut)
def update_sensor_maintenance(
    sensor_id: str,
    payload: SensorMaintenanceUpdate,
    db: Session = Depends(get_db),
):
    seed_sensors_if_empty(db)
    sensor = db.query(SensorMaintenance).filter(SensorMaintenance.sensor_id == sensor_id).first()
    if not sensor:
        raise HTTPException(status_code=404, detail=f"Sensor '{sensor_id}' no encontrado")

    updates = payload.model_dump(exclude_unset=True)
    for key, val in updates.items():
        setattr(sensor, key, val)

    db.commit()
    db.refresh(sensor)
    return sensor


@router.get("/logs", response_model=List[MaintenanceLogOut])
def list_maintenance_logs(
    sensor_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = db.query(MaintenanceLog)
    if sensor_id:
        query = query.filter(MaintenanceLog.sensor_id == sensor_id)
    return query.order_by(MaintenanceLog.fecha.desc(), MaintenanceLog.id.desc()).limit(limit).all()
