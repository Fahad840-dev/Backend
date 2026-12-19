from app.core.database import get_supabase


def test_database_connection():
    try:
        supabase = get_supabase()

        supabase.table("profiles").select("id").limit(1).execute()

        print("SUCCESS: Supabase connection established.")
        print("SUCCESS: Profiles table is accessible.")
        return True

    except Exception as error:
        print("FAILED: Database connection failed.")
        print("Error type:", type(error).__name__)
        return False


if __name__ == "__main__":
    success = test_database_connection()
    raise SystemExit(0 if success else 1)
from app.core.config import get_settings
from app.core.database import get_supabase
import re

secret = ""

try:
    settings = get_settings()
    secret = settings.SUPABASE_SECRET_KEY.get_secret_value()

    print("Configuration loaded successfully")
    print("Secret key format valid:", secret.startswith("sb_secret_"))

    supabase = get_supabase()
    print("Supabase client initialized")

    supabase.table("profiles").select("id").limit(1).execute()

    print("SUCCESS: Database connected")

except Exception as error:
    message = str(error)

    if secret:
        message = message.replace(secret, "[REDACTED]")

    message = re.sub(
        r"sb_(secret|publishable)_[A-Za-z0-9_-]+",
        "[REDACTED]",
        message
    )

    print("FAILED: Database connection")
    print("Error type:", type(error).__name__)
    print("Error details:", message)