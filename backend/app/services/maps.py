import math
import logging
from datetime import datetime, timezone, timedelta
import httpx
from app.core.database import get_connection
from app.core.config import get_settings

logger = logging.getLogger(__name__)

def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.asin(math.sqrt(a))
    return R * c

def get_route(origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> dict:
    o_lat = round(origin_lat, 4)
    o_lng = round(origin_lng, 4)
    d_lat = round(dest_lat, 4)
    d_lng = round(dest_lng, 4)
    cache_key = f"{o_lat},{o_lng}->{d_lat},{d_lng}"

    now = datetime.now(timezone.utc)
    today = now.date()

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT distance_km, duration_seconds, expires_at FROM route_cache WHERE cache_key = %s AND expires_at > %s",
                (cache_key, now)
            )
            row = cursor.fetchone()
            if row:
                if isinstance(row, dict):
                    distance_km = row["distance_km"]
                    duration_sec = row["duration_seconds"]
                else:
                    distance_km = float(row[0])
                    duration_sec = int(row[1])
                return {
                    "distance_km": distance_km,
                    "duration_seconds": duration_sec,
                    "approximate": False
                }

    approximate = True
    distance_km = haversine_distance_km(origin_lat, origin_lng, dest_lat, dest_lng) * 1.3
    duration_seconds = int((distance_km / 30.0) * 3600)

    settings = get_settings()

    if settings and settings.GOOGLE_ROUTES_API_KEY:
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO map_usage_daily (day, route_requests, fallback_requests) VALUES (%s, 1, 0) ON CONFLICT (day) DO UPDATE SET route_requests = map_usage_daily.route_requests + 1 RETURNING route_requests, fallback_requests",
                        (today,)
                    )
                    usage = cursor.fetchone()
                    if usage and isinstance(usage, dict) and usage.get("route_requests", 0) > (settings.MAPS_DAILY_ROUTE_LIMIT or 0) * 0.8:
                        logger.warning(f"Google Routes API daily usage at {usage.get('route_requests', 0)} / {settings.MAPS_DAILY_ROUTE_LIMIT}")

            url = "https://routes.googleapis.com/directions/v2:computeRoutes"
            headers = {
                "Content-Type": "application/json",
                "X-Goog-Api-Key": settings.GOOGLE_ROUTES_API_KEY,
                "X-Goog-FieldMask": "routes.distanceMeters,routes.duration"
            }
            payload = {
                "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lng}}},
                "destination": {"location": {"latLng": {"latitude": dest_lat, "longitude": dest_lng}}},
                "travelMode": "DRIVE"
            }
            with httpx.Client(timeout=5.0) as client:
                res = client.post(url, json=payload, headers=headers)
                if res.status_code == 200:
                    data = res.json()
                    routes = data.get("routes", [])
                    if routes:
                        r = routes[0]
                        meters = r.get("distanceMeters", 0)
                        dur_str = r.get("duration", "0s")
                        dur_sec = int(dur_str.rstrip("s")) if dur_str.endswith("s") else int(float(dur_str))
                        distance_km = round(meters / 1000.0, 2)
                        duration_seconds = dur_sec
                        approximate = False
        except Exception as e:
            logger.error(f"Google Routes API call failed: {e}")
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO map_usage_daily (day, route_requests, fallback_requests) VALUES (%s, 0, 1) ON CONFLICT (day) DO UPDATE SET fallback_requests = map_usage_daily.fallback_requests + 1",
                        (today,)
                    )

    if approximate:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO map_usage_daily (day, route_requests, fallback_requests) VALUES (%s, 0, 1) ON CONFLICT (day) DO UPDATE SET fallback_requests = map_usage_daily.fallback_requests + 1",
                    (today,)
                )

    expires_at = now + timedelta(seconds=(get_settings().ROUTE_CACHE_TTL_SECONDS if get_settings() else 3600))
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO route_cache (cache_key, provider, distance_km, duration_seconds, origin_lat, origin_lng, dest_lat, dest_lng, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (cache_key) DO UPDATE SET distance_km = EXCLUDED.distance_km, duration_seconds = EXCLUDED.duration_seconds, expires_at = EXCLUDED.expires_at",
                (cache_key, "google" if not approximate else "haversine", distance_km, duration_seconds, origin_lat, origin_lng, dest_lat, dest_lng, expires_at)
            )
        connection.commit()

    return {
        "distance_km": distance_km,
        "duration_seconds": duration_seconds,
        "approximate": approximate
    }
