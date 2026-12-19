from getpass import getpass

import httpx
from fastapi.testclient import TestClient
from app.main import app


def main():
    api_key = getpass("Firebase Web API Key: ")
    email = input("Test user email: ")
    password = getpass("Test user password: ")

    response = httpx.post(
        "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
        params={"key": api_key},
        json={
            "email": email,
            "password": password,
            "returnSecureToken": True
        },
        timeout=30
    )

    if response.status_code != 200:
        print("Firebase login failed:", response.status_code)
        return

    data = response.json()

    print("Firebase login: SUCCESS")

    client = TestClient(app)

    result = client.get(
        "/auth/me",
        headers={
            "Authorization": "Bearer " + data["idToken"]
        }
    )

    print("Backend status:", result.status_code)
    print("UID matches:", result.json().get("uid") == data["localId"])


if __name__ == "__main__":
    main()