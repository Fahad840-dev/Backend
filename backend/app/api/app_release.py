from fastapi import APIRouter

from app.services.eas_releases import get_android_release

router = APIRouter(prefix="/app", tags=["app"])


@router.get("/android/latest")
def latest_android_release():
    return get_android_release()
