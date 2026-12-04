from sqlalchemy import Column, Integer, Float, Boolean, String, DateTime, func
from app.database.session import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    password_hash = Column(String)
    role = Column(String, default="mantenimiento")
    reset_token = Column(String, nullable=True)

class TelemetryRecord(Base):
    __tablename__ = "telemetry_logs"
    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
    
    # Sensores
    temperatura = Column(Float, default=0.0)
    humedad = Column(Float, default=0.0)
    ph = Column(Float, default=0.0)
    tds = Column(Float, default=0.0)
    turbidez = Column(Float, default=0.0)
    aguaAnalogico = Column(Float, default=0.0)
    caudal = Column(Float, default=0.0)
    suelo = Column("oxigeno", Float, default=0.0)
    presion = Column(Float, default=0.0)
    aire = Column(Float, default=0.0)
    sedimento = Column(Float, default=0.0)
    temp_liquido = Column(Float, default=0.0)
    
    # IA
    is_anomaly = Column(Boolean, default=False)
    anomaly_score = Column(Float, default=0.0)
    status_label = Column(String, default="normal")
    anomalous_sensors = Column(String, default="")


class SensorMaintenance(Base):
    __tablename__ = "sensor_maintenance"
    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(String, unique=True, index=True, nullable=False)
    nombre = Column(String, nullable=False)
    modelo = Column(String, default="")
    tipo_sensor = Column(String, default="")
    esp_origen = Column(String, default="ESP32-01")
    fase = Column(String, default="Fase 01: Pre-Filtración")
    fecha_instalacion = Column(String, default="14/10/2026")
    vida_util_meses = Column(Integer, default=24)
    horas_operativas = Column(Float, default=720.0)
    salud_porcentaje = Column(Integer, default=95)
    frecuencia_mant_dias = Column(Integer, default=90)
    proximo_mantenimiento = Column(String, default="En 90 días")
    ultima_calibracion = Column(DateTime(timezone=True), nullable=True)
    estado_fisico = Column(String, default="operativo")
    observaciones = Column(String, default="")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MaintenanceLog(Base):
    __tablename__ = "maintenance_logs"
    id = Column(Integer, primary_key=True, index=True)
    sensor_id = Column(String, index=True, nullable=False)
    sensor_nombre = Column(String, nullable=False)
    tipo_accion = Column(String, nullable=False)  # Calibración | Limpieza | Inspección | Reemplazo
    tecnico = Column(String, default="mantenimiento")
    nota = Column(String, default="")
    salud_anterior = Column(Integer, default=95)
    salud_nueva = Column(Integer, default=100)
    fecha = Column(DateTime(timezone=True), server_default=func.now())
