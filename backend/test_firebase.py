from app.core.firebase_config import firebase_app
from firebase_admin import auth

try:
    auth.list_users(max_results=1, app=firebase_app)

    print("SUCCESS: Firebase connected")
    print("Project:", firebase_app.project_id)
    print("Authentication: Working")

except Exception as error:
    print("FAILED: Firebase connection")
    print("Error type:", type(error).__name__)