from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class MaintenanceInterventionCreate(BaseModel):
    sensor_id: str
    tipo_accion: str = Field(..., description="Calibración | Limpieza | Inspección | Reemplazo")
    tecnico: str = "mantenimiento"
    nota: str = ""
    salud_nueva: Optional[int] = Field(None, ge=0, le=100)


class SensorMaintenanceUpdate(BaseModel):
    vida_util_meses: Optional[int] = Field(None, ge=1, le=120)
    horas_operativas: Optional[float] = Field(None, ge=0)
    salud_porcentaje: Optional[int] = Field(None, ge=0, le=100)
    frecuencia_mant_dias: Optional[int] = Field(None, ge=7, le=730)
    proximo_mantenimiento: Optional[str] = None
    estado_fisico: Optional[str] = None
    observaciones: Optional[str] = None


class SensorMaintenanceOut(BaseModel):
    sensor_id: str
    nombre: str
    modelo: str
    tipo_sensor: str
    esp_origen: str
    fase: str
    fecha_instalacion: str
    vida_util_meses: int
    horas_operativas: float
    salud_porcentaje: int
    frecuencia_mant_dias: int
    proximo_mantenimiento: str
    ultima_calibracion: Optional[datetime] = None
    estado_fisico: str
    observaciones: str

    class Config:
        from_attributes = True


class MaintenanceLogOut(BaseModel):
    id: int
    sensor_id: str
    sensor_nombre: str
    tipo_accion: str
    tecnico: str
    nota: str
    salud_anterior: int
    salud_nueva: int
    fecha: Optional[datetime] = None

    class Config:
        from_attributes = True
