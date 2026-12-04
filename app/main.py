from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from app.api.routes import auth, telemetry, maintenance
from app.services.ai_engine import ai_model

from app.database.session import engine, Base, SessionLocal
from app.database.models import User, TelemetryRecord, SensorMaintenance, MaintenanceLog
from app.api.routes.maintenance import seed_sensors_if_empty

# Crear tablas en la base de datos si no existen e inicializar catálogo de mantenimiento
try:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as _db:
        seed_sensors_if_empty(_db)
except Exception as _e:
    print(f"[startup] Advertencia inicializando tablas: {_e}")

app = FastAPI(title="Telemetry AI Service Pro", version="2.0")

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(telemetry.router)
app.include_router(maintenance.router)

@app.get("/")
def read_root():
    return {"status": "AI Service Running", "trained": ai_model.is_trained}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8001, reload=True)
