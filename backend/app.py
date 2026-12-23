import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import auth, health, network, device, patients, sessions, diagnostics, research

app = FastAPI(
    title="HemoPi Backend API",
    description="Raspberry Pi Portable Non-Invasive Hemoglobin Analyzer Backend",
    version="2.0.0"
)

_ENV = os.getenv("HEMOPI_ENV", "development").strip().lower()
_RAW_ORIGINS = os.getenv("HEMOPI_ALLOWED_ORIGINS", "").strip()
if _RAW_ORIGINS:
    _ALLOWED_ORIGINS = [o.strip() for o in _RAW_ORIGINS.split(",") if o.strip()]
elif _ENV == "production":
    raise RuntimeError("HEMOPI_ALLOWED_ORIGINS must be explicitly set in production.")
else:
    _ALLOWED_ORIGINS = [
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://hemopi.local:8000",
    ]

if _ENV == "production" and "*" in _ALLOWED_ORIGINS:
    raise RuntimeError("Wildcard CORS '*' is forbidden in production.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Device-Id"],
)

app.include_router(auth.router)
app.include_router(health.router)
app.include_router(network.router)
app.include_router(device.router)
app.include_router(patients.router)
app.include_router(sessions.router)
app.include_router(diagnostics.router)
app.include_router(research.router)

@app.get("/")
def root():
    return {
        "service": "HemoPi API",
        "status": "OPERATIONAL",
        "docs": "/docs"
    }
