import time

import firebase_admin
from firebase_admin import auth, exceptions
from google.auth.exceptions import GoogleAuthError

from app.core.config import get_settings

_settings = get_settings()

try:
    firebase_app = firebase_admin.get_app()
except ValueError:
    firebase_app = firebase_admin.initialize_app(
        options={"projectId": _settings.FIREBASE_PROJECT_ID}
    )

CHECK_REVOKED = _settings.FIREBASE_CHECK_REVOKED

_NON_RETRYABLE_AUTH_ERRORS = (
    auth.InvalidIdTokenError,
    auth.ExpiredIdTokenError,
    auth.RevokedIdTokenError,
    auth.UserDisabledError,
    auth.UserNotFoundError,
)


def verify_firebase_token(
    id_token: str,
    check_revoked: bool | None = None,
):
    should_check_revoked = (
        CHECK_REVOKED if check_revoked is None else check_revoked
    )
    last_error: Exception | None = None

    # Local JWT verification using cached Google public keys avoids hitting
    # the Admin API on every request (which causes transient 503 errors).
    for attempt in range(3):
        try:
            return auth.verify_id_token(
                id_token,
                app=firebase_app,
                check_revoked=should_check_revoked,
                clock_skew_seconds=10,
            )
        except _NON_RETRYABLE_AUTH_ERRORS:
            raise
        except (exceptions.FirebaseError, GoogleAuthError) as error:
            last_error = error
            if should_check_revoked:
                should_check_revoked = False
                continue
            if attempt < 2:
                time.sleep(0.25 * (attempt + 1))

    if last_error is not None:
        raise last_error
    raise RuntimeError("Token verification failed")
