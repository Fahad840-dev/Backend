from datetime import datetime, timezone
import logging
import time

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_LATEST_BUILDS_QUERY = """
query LatestAndroidBuilds($appId: String!, $limit: Int!, $filter: BuildFilter) {
  app {
    byId(appId: $appId) {
      id
      name
      slug
      ownerAccount {
        name
      }
      builds(offset: 0, limit: $limit, filter: $filter) {
        id
        status
        platform
        buildProfile
        appVersion
        appBuildVersion
        gitCommitHash
        gitCommitMessage
        createdAt
        completedAt
        expirationDate
        error {
          errorCode
          message
        }
        artifacts {
          buildUrl
          applicationArchiveUrl
        }
      }
    }
  }
}
"""

_CACHE_TTL_SECONDS = 20
_ERROR_CACHE_TTL_SECONDS = 5
_cache: dict[str, object] = {"expires_at": 0.0, "data": None}

_STATUS_LABELS = {
    "NEW": "Queued",
    "IN_QUEUE": "In queue",
    "IN_PROGRESS": "Building",
    "FINISHED": "Ready",
    "ERRORED": "Failed",
    "CANCELED": "Canceled",
    "PENDING_CANCEL": "Canceling",
}
_ACTIVE_STATUSES = {"NEW", "IN_QUEUE", "IN_PROGRESS", "PENDING_CANCEL"}


def clear_release_cache() -> None:
    _cache["expires_at"] = 0.0
    _cache["data"] = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _app_info(settings) -> dict:
    return {
        "name": "EV Care",
        "package": "com.evcare.owner",
        "platform": "android",
        "project_id": settings.EAS_PROJECT_ID,
    }


def _unavailable(settings, message: str) -> dict:
    return {
        "app": _app_info(settings),
        "state": "unavailable",
        "message": message,
        "latest_build": None,
        "release": None,
        "update_in_progress": False,
        "checked_at": _utc_now(),
    }


def _parse_version_code(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _normalize_build(build: dict, app: dict) -> dict:
    status = str(build.get("status") or "UNKNOWN").upper()
    artifacts = build.get("artifacts") or {}
    artifact_url = (
        artifacts.get("applicationArchiveUrl")
        or artifacts.get("buildUrl")
        or None
    )
    error = build.get("error") or {}
    owner = ((app.get("ownerAccount") or {}).get("name")) or ""
    slug = app.get("slug") or ""
    build_id = build.get("id") or ""
    build_page_url = (
        f"https://expo.dev/accounts/{owner}/projects/{slug}/builds/{build_id}"
        if owner and slug and build_id
        else None
    )
    return {
        "id": build_id,
        "status": status.lower(),
        "status_label": _STATUS_LABELS.get(status, "Unknown"),
        "version": build.get("appVersion"),
        "version_code": _parse_version_code(build.get("appBuildVersion")),
        "commit": build.get("gitCommitHash"),
        "commit_message": build.get("gitCommitMessage"),
        "created_at": build.get("createdAt"),
        "completed_at": build.get("completedAt"),
        "expires_at": build.get("expirationDate"),
        "download_url": artifact_url if status == "FINISHED" else None,
        "download_source": "expo" if status == "FINISHED" and artifact_url else None,
        "build_url": build_page_url,
        "error_message": error.get("message") if isinstance(error, dict) else None,
    }


def _github_release_asset_url(settings, version_code: int | None) -> str | None:
    if not version_code or not settings.GITHUB_REPO:
        return None
    repo = settings.GITHUB_REPO.strip("/")
    prefix = settings.GITHUB_ANDROID_RELEASE_PREFIX
    asset = settings.GITHUB_ANDROID_ASSET_NAME.lstrip("/")
    return (
        f"https://github.com/{repo}/releases/download/"
        f"{prefix}{version_code}/{asset}"
    )


def _resolve_release_download(settings, build: dict) -> dict:
    expo_url = build.get("download_url")
    if not expo_url:
        return build

    github_url = _github_release_asset_url(settings, build.get("version_code"))
    if github_url:
        try:
            response = httpx.head(
                github_url,
                follow_redirects=True,
                timeout=5.0,
            )
            if response.status_code == 200:
                build = dict(build)
                build["download_url"] = github_url
                build["download_source"] = "github"
        except httpx.HTTPError:
            logger.warning("Could not verify GitHub APK asset URL", exc_info=True)

    return build


def _fetch_builds(settings) -> tuple[dict, list[dict]]:
    if not settings.EAS_ACCESS_TOKEN:
        raise RuntimeError("EAS access token is not configured")

    payload = {
        "query": _LATEST_BUILDS_QUERY,
        "variables": {
            "appId": settings.EAS_PROJECT_ID,
            "limit": 10,
            "filter": {
                "platform": "ANDROID",
                "buildProfile": settings.EAS_BUILD_PROFILE,
            },
        },
    }
    response = httpx.post(
        settings.EAS_GRAPHQL_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {settings.EAS_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        },
        timeout=15.0,
    )
    response.raise_for_status()
    body = response.json()
    if body.get("errors"):
        raise RuntimeError("Expo API returned GraphQL errors")

    app = ((body.get("data") or {}).get("app") or {}).get("byId")
    if not app:
        raise RuntimeError("Expo app was not found")
    builds = app.get("builds") or []
    builds.sort(key=lambda item: item.get("createdAt") or "", reverse=True)
    return app, builds


def get_android_release() -> dict:
    settings = get_settings()
    now = time.time()
    if _cache["data"] is not None and float(_cache["expires_at"]) > now:
        return _cache["data"]  # type: ignore[return-value]

    try:
        app, builds = _fetch_builds(settings)
    except Exception:
        logger.exception("Failed to fetch Android release status from Expo")
        data = _unavailable(
            settings,
            "Release status is temporarily unavailable. Please try again shortly.",
        )
        _cache.update(data=data, expires_at=now + _ERROR_CACHE_TTL_SECONDS)
        return data

    normalized = [_normalize_build(build, app) for build in builds]
    latest_build = normalized[0] if normalized else None
    release = next(
        (
            build
            for build in normalized
            if build["status"] == "finished" and build.get("download_url")
        ),
        None,
    )
    if release is not None:
        release = _resolve_release_download(settings, release)
        if latest_build and latest_build["id"] == release["id"]:
            latest_build = release

    if latest_build and latest_build["status"].upper() in _ACTIVE_STATUSES:
        state = "building"
    elif release is not None:
        state = "ready"
    else:
        state = "no_release"

    data = {
        "app": _app_info(settings),
        "state": state,
        "message": None,
        "latest_build": latest_build,
        "release": release,
        "update_in_progress": state == "building",
        "checked_at": _utc_now(),
    }
    _cache.update(data=data, expires_at=now + _CACHE_TTL_SECONDS)
    return data
