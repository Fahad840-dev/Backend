import firebase_admin
from firebase_admin import auth

try:
    firebase_app = firebase_admin.get_app()
except ValueError:
    firebase_app = firebase_admin.initialize_app(
        options={"projectId": "evca-adce8"}
    )


def verify_firebase_token(id_token: str):
    return auth.verify_id_token(
        id_token,
        app=firebase_app,
        check_revoked=True
    )