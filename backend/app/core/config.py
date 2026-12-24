import json
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "EV Care API"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"

    DATABASE_URL: str = (
        "postgresql://evcare:evcare@localhost:5432/evcare"
    )
    DB_POOL_MIN_SIZE: int = 1
    DB_POOL_MAX_SIZE: int = 10
    CORS_ORIGINS: str = (
        "http://localhost:8081,http://127.0.0.1:8081,"
        "http://localhost:19006,http://127.0.0.1:19006,"
        "http://localhost:5173,http://127.0.0.1:5173,"
        "https://evcare-web.vercel.app"
    )
    NEON_AUTH_BASE_URL: str = (
        "https://ep-lingering-surf-bi4ycovi.neonauth.c-5.ap-southeast-1"
        ".aws.neon.tech/neondb/auth"
    )
    NEON_AUTH_JWKS_URL: str = ""
    NEON_AUTH_TRUSTED_ORIGIN: str = "https://evcare-web.vercel.app"
    APP_SESSION_TTL_DAYS: int = 30
    NATIVE_HANDOFF_TTL_SECONDS: int = 120

    GOOGLE_ROUTES_API_KEY: str = ""
    MAPS_PROVIDER: str = "haversine"
    MAPS_DAILY_ROUTE_LIMIT: int = 500
    ROUTE_CACHE_TTL_SECONDS: int = 3600
    TRACKING_STALE_SECONDS: int = 60
    TRACKING_ARRIVAL_RADIUS_M: int = 80
    TRACKING_RETENTION_HOURS: int = 24
    MILEAGE_FALLBACK_KM_PER_DAY: int = 40
    REMINDER_CRON_SECRET: str = ""
    EXPO_PUSH_URL: str = "https://exp.host/--/api/v2/push/send"
    EXPO_PUSH_ACCESS_TOKEN: str = ""

    EAS_GRAPHQL_URL: str = "https://api.expo.dev/graphql"
    EAS_PROJECT_ID: str = "cae96096-7749-4e02-bffd-62b5c7eb6e00"
    EAS_BUILD_PROFILE: str = "production"
    EAS_ACCESS_TOKEN: str = ""
    GITHUB_REPO: str = "Fahad840-dev/Frontend"
    GITHUB_ANDROID_RELEASE_PREFIX: str = "android-build-"
    GITHUB_ANDROID_ASSET_NAME: str = "ev-care-owner.apk"

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        raw = (self.CORS_ORIGINS or "").strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
        return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
