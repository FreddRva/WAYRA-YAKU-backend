from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.database.models import TelemetryRecord
from app.schemas.telemetry import TelemetryData
from app.services.ai_engine import ai_model
from app.services.forecast_engine import forecast_engine

router = APIRouter(tags=["telemetry"])

@router.post("/api/telemetry/push")
def push_telemetry(data: TelemetryData, db: Session = Depends(get_db)):
    # 1. Obtener el último registro para heredar los valores de los otros ESP32
    last_record = db.query(TelemetryRecord).order_by(TelemetryRecord.timestamp.desc()).first()
    
    # 2. Obtener SOLO los datos que este ESP32 específico envió en su JSON
    provided_data = data.model_dump(exclude_unset=True)
    
    # 3. Mezclar los datos: Tomamos lo último conocido y lo pisamos con lo nuevo
    merged_data = {
        "temperatura": getattr(last_record, 'temperatura', 0.0) if last_record else 0.0,
        "humedad": getattr(last_record, 'humedad', 0.0) if last_record else 0.0,
        "ph": getattr(last_record, 'ph', 0.0) if last_record else 0.0,
        "tds": getattr(last_record, 'tds', 0.0) if last_record else 0.0,
        "turbidez": getattr(last_record, 'turbidez', 0.0) if last_record else 0.0,
        "aguaAnalogico": getattr(last_record, 'aguaAnalogico', 0.0) if last_record else 0.0,
        "caudal": getattr(last_record, 'caudal', 0.0) if last_record else 0.0,
        "suelo": getattr(last_record, 'suelo', 0.0) if last_record else 0.0,
        "presion": getattr(last_record, 'presion', 0.0) if last_record else 0.0,
        "aire": getattr(last_record, 'aire', 0.0) if last_record else 0.0,
        "sedimento": getattr(last_record, 'sedimento', 0.0) if last_record else 0.0,
        "temp_liquido": getattr(last_record, 'temp_liquido', 0.0) if last_record else 0.0,
    }
    
    merged_data.update(provided_data)

    if not ai_model.is_trained:
        ai_model.train("history.csv")
        
    resultado_ia = ai_model.predict_anomaly(merged_data)
    
    nuevo_registro = TelemetryRecord(
        **merged_data,
        is_anomaly=resultado_ia["is_anomaly"],
        anomaly_score=resultado_ia["anomaly_score"],
        status_label=resultado_ia["status"],
        anomalous_sensors=",".join(resultado_ia["anomalous_sensors"])
    )
    
    try:
        db.add(nuevo_registro)
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    
    return {"status": "success", "ai_result": resultado_ia}

@router.get("/api/telemetry/latest")
def get_latest_telemetry(db: Session = Depends(get_db)):
    record = db.query(TelemetryRecord).order_by(TelemetryRecord.timestamp.desc()).first()
    if not record:
        return {}
    return {
        "timestamp": record.timestamp.isoformat() if record.timestamp else None,
        "temperatura": record.temperatura,
        "humedad": record.humedad,
        "ph": record.ph,
        "tds": record.tds,
        "turbidez": record.turbidez,
        "aguaAnalogico": record.aguaAnalogico,
        "caudal": record.caudal,
        "suelo": record.suelo,
        "presion": record.presion,
        "aire": record.aire,
        "sedimento": record.sedimento,
        "temp_liquido": record.temp_liquido,
        "is_anomaly": record.is_anomaly,
        "anomaly_score": record.anomaly_score,
        "status": record.status_label,
        "anomalous_sensors": record.anomalous_sensors.split(",") if record.anomalous_sensors else []
    }

def _adelgazar(records: list, paso_seg: int) -> list:
    """Conserva un registro cada `paso_seg` segundos (lista ascendente). Con 0 no adelgaza."""
    if paso_seg <= 0 or not records:
        return records
    kept = [records[0]]
    for r in records[1:]:
        if (r.timestamp - kept[-1].timestamp).total_seconds() >= paso_seg:
            kept.append(r)
    return kept


def _registros_recientes(db: Session, limit: int, horas: Optional[float], paso_seg: int) -> list:
    """Registros en orden ascendente. Sin `horas` se mantiene el comportamiento original (últimos N)."""
    query = db.query(TelemetryRecord)
    if horas is None:
        return list(reversed(query.order_by(TelemetryRecord.timestamp.desc()).limit(limit).all()))
    desde = datetime.now(timezone.utc) - timedelta(hours=horas)
    rows = query.filter(TelemetryRecord.timestamp >= desde).order_by(TelemetryRecord.timestamp.asc()).all()
    return _adelgazar(rows, paso_seg)[-limit:]


@router.get("/api/telemetry/history")
def get_telemetry_history(
    limit: int = Query(50, ge=1, le=20000),
    horas: Optional[float] = Query(None, gt=0, le=48),
    paso_seg: int = Query(0, ge=0, le=3600),
    db: Session = Depends(get_db),
):
    """Historial para gráficas y bitácora.

    - `limit`: máximo de registros devueltos (por defecto 50, compatible con versiones previas).
    - `horas`: si se indica, devuelve solo la ventana de las últimas N horas.
    - `paso_seg`: adelgaza la serie conservando un registro cada N segundos.
    """
    records = _registros_recientes(db, limit, horas, paso_seg)
    if not records:
        return []

    return [
        {
            "hora": r.timestamp.isoformat() if r.timestamp else None,
            "temperatura": r.temperatura,
            "humedad": r.humedad,
            "ph": r.ph,
            "tds": r.tds,
            "turbidez": r.turbidez,
            "aguaAnalogico": r.aguaAnalogico,
            "caudal": r.caudal,
            "volumen": 0.0,
            "suelo": r.suelo,
            "presion": r.presion,
            "aire": r.aire,
            "sedimento": r.sedimento,
            "temp_liquido": r.temp_liquido,
            "is_anomaly": r.is_anomaly,
            "anomaly_score": r.anomaly_score,
            "status": r.status_label,
            "anomalous_sensors": r.anomalous_sensors.split(",") if r.anomalous_sensors else []
        }
        for r in records
    ]


@router.get("/api/telemetry/forecast")
def get_telemetry_forecast(db: Session = Depends(get_db)):
    """Pronóstico operativo multidiario (7 días) y comparativa estacional (mes anterior, actual y siguiente)."""
    return forecast_engine.generate_forecast(db)


@router.post("/api/telemetry/simulate")
def simulate_telemetry(
    escenario: str = Query("normal", description="normal | turbidez | ph | hidraulica"),
    db: Session = Depends(get_db),
):
    """Genera e inyecta una trama simulada evaluándola con Isolation Forest + Filtro MAD."""
    import random
    base = {
        "temperatura": round(16.8 + random.uniform(-0.6, 0.6), 1),
        "humedad": round(63.5 + random.uniform(-2.0, 2.0), 1),
        "ph": round(7.24 + random.uniform(-0.08, 0.08), 2),
        "tds": round(142.0 + random.uniform(-6.0, 6.0), 1),
        "turbidez": round(1.8 + random.uniform(-0.3, 0.3), 2),
        "aguaAnalogico": round(1690 + random.uniform(-35, 35), 0),
        "caudal": round(17.8 + random.uniform(-0.5, 0.5), 2),
        "suelo": round(2180 + random.uniform(-45, 45), 0),
        "presion": round(732.4 + random.uniform(-0.8, 0.8), 1),
        "aire": round(520 + random.uniform(-20, 20), 0),
        "sedimento": round(6.4 + random.uniform(-0.8, 0.8), 1),
        "temp_liquido": round(14.4 + random.uniform(-0.4, 0.4), 1),
    }
    if escenario == "turbidez":
        base["turbidez"] = round(65.0 + random.uniform(-3.0, 3.0), 2)
        base["tds"] = round(680.0 + random.uniform(-15.0, 15.0), 1)
        base["sedimento"] = round(75.0 + random.uniform(-4.0, 4.0), 1)
        base["caudal"] = round(11.4 + random.uniform(-0.4, 0.4), 2)
    elif escenario == "ph":
        base["ph"] = round(4.82 + random.uniform(-0.1, 0.1), 2)
        base["tds"] = round(565.0 + random.uniform(-12.0, 12.0), 1)
    elif escenario == "hidraulica":
        base["caudal"] = round(26.5 + random.uniform(-0.5, 0.5), 2)
        base["temperatura"] = round(47.2 + random.uniform(-0.7, 0.7), 1)
        base["temp_liquido"] = round(43.5 + random.uniform(-0.6, 0.6), 1)
        base["aguaAnalogico"] = round(3800 + random.uniform(-40, 40), 0)

    if not ai_model.is_trained:
        ai_model.train("history.csv")

    resultado_ia = ai_model.predict_anomaly(base)
    nuevo_registro = TelemetryRecord(
        **base,
        is_anomaly=resultado_ia["is_anomaly"],
        anomaly_score=resultado_ia["anomaly_score"],
        status_label=resultado_ia["status"],
        anomalous_sensors=",".join(resultado_ia["anomalous_sensors"]),
    )
    db.add(nuevo_registro)
    db.commit()
    return {"status": "success", "escenario": escenario, "data": base, "ai_result": resultado_ia}
