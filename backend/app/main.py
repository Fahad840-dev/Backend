from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.app_release import router as app_release_router
from app.api.auth import router as auth_router
from app.api.garage import router as garage_router
from app.api.emergency import router as emergency_router
from app.api.mechanic_requests import router as mechanic_router
from app.api.partner_matching import router as partner_router
from app.api.tracking import router as tracking_router
from app.api.roadside import router as roadside_router
from app.api.stations import router as stations_router
from app.api.estimates import router as estimates_router
from app.api.notifications import router as notifications_router
from app.core.config import get_settings
from app.core.database import check_database_connection, close_pool
from app.core.migrations import run_migrations

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    check_database_connection()
    run_migrations()
    yield
    close_pool()


app = FastAPI(
    title=settings.APP_NAME,
    description="EV Care and Smart Mobility Platform",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=(
        r"^https?://(localhost|127\.0\.0\.1|"
        r"192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})"
        r"(:\d+)?$"
    ),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(app_release_router)
app.include_router(auth_router)
app.include_router(garage_router)
app.include_router(emergency_router)
app.include_router(mechanic_router)
app.include_router(partner_router)
app.include_router(tracking_router)
app.include_router(roadside_router)
app.include_router(stations_router)
app.include_router(notifications_router)
app.include_router(estimates_router)


@app.get("/")
def root():
    return {"message": "Welcome to EV Care API"}


@app.get("/health")
def health():
    check_database_connection()
    return {"status": "healthy"}
