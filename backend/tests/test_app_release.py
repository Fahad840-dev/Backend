from app.api import app_release
from app.services.eas_releases import _github_release_asset_url, _normalize_build


def _sample_build(**overrides):
    build = {
        "id": "6f4bf34d-0736-4817-b846-2cc9b97df656",
        "status": "FINISHED",
        "platform": "ANDROID",
        "buildProfile": "production",
        "appVersion": "1.0.0",
        "appBuildVersion": "4",
        "gitCommitHash": "d9819c8d1234567890abcdef",
        "gitCommitMessage": "feat(android): release workflow",
        "createdAt": "2026-12-24T06:55:00.000Z",
        "completedAt": "2026-12-24T07:11:56.253Z",
        "expirationDate": "2027-01-07T06:58:07.000Z",
        "error": None,
        "artifacts": {
            "buildUrl": "https://expo.dev/artifacts/eas/test.apk",
            "applicationArchiveUrl": "https://expo.dev/artifacts/eas/test.apk",
        },
    }
    build.update(overrides)
    return build


def test_normalize_finished_build_exposes_download():
    build = _normalize_build(
        _sample_build(),
        {"slug": "ev-care", "ownerAccount": {"name": "ev_care-platform"}},
    )
    assert build["status"] == "finished"
    assert build["status_label"] == "Ready"
    assert build["version_code"] == 4
    assert build["download_url"] == "https://expo.dev/artifacts/eas/test.apk"
    assert build["download_source"] == "expo"
    assert build["build_url"].endswith(
        "/accounts/ev_care-platform/projects/ev-care/builds/"
        "6f4bf34d-0736-4817-b846-2cc9b97df656"
    )


def test_normalize_unfinished_build_hides_download():
    build = _normalize_build(
        _sample_build(status="IN_PROGRESS", completedAt=None),
        {"slug": "ev-care", "ownerAccount": {"name": "ev_care-platform"}},
    )
    assert build["status"] == "in_progress"
    assert build["status_label"] == "Building"
    assert build["download_url"] is None
    assert build["download_source"] is None


def test_github_release_asset_url():
    class DummySettings:
        GITHUB_REPO = "Fahad840-dev/Frontend"
        GITHUB_ANDROID_RELEASE_PREFIX = "android-build-"
        GITHUB_ANDROID_ASSET_NAME = "ev-care-owner.apk"

    assert (
        _github_release_asset_url(DummySettings(), 5)
        == "https://github.com/Fahad840-dev/Frontend/releases/download/"
        "android-build-5/ev-care-owner.apk"
    )
    assert _github_release_asset_url(DummySettings(), None) is None


def test_latest_release_endpoint_is_public(client, monkeypatch):
    payload = {
        "app": {
            "name": "EV Care",
            "package": "com.evcare.owner",
            "platform": "android",
            "project_id": "cae96096-7749-4e02-bffd-62b5c7eb6e00",
        },
        "state": "ready",
        "message": None,
        "latest_build": None,
        "release": None,
        "update_in_progress": False,
        "checked_at": "2026-12-24T07:30:00Z",
    }
    monkeypatch.setattr(app_release, "get_android_release", lambda: payload)
    response = client.get("/app/android/latest")
    assert response.status_code == 200
    assert response.json() == payload


def test_latest_release_endpoint_unavailable(client, monkeypatch):
    payload = {
        "app": {
            "name": "EV Care",
            "package": "com.evcare.owner",
            "platform": "android",
            "project_id": "cae96096-7749-4e02-bffd-62b5c7eb6e00",
        },
        "state": "unavailable",
        "message": "Release status is temporarily unavailable.",
        "latest_build": None,
        "release": None,
        "update_in_progress": False,
        "checked_at": "2026-12-24T07:30:00Z",
    }
    monkeypatch.setattr(app_release, "get_android_release", lambda: payload)
    response = client.get("/app/android/latest")
    assert response.status_code == 200
    assert response.json()["state"] == "unavailable"
