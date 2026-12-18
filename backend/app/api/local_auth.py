import sqlite3
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr, Field

from app.core.local_database import get_connection
from app.core.security import hash_password

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    phone: str | None = Field(default=None, max_length=20)


@router.post("/register", status_code=201)
def register(data: RegisterRequest):

    email = data.email.lower()
    hashed_password = hash_password(data.password)

    try:
        with closing(get_connection()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (email, password_hash)
                    VALUES (?, ?)
                    """,
                    (email, hashed_password)
                )

                user_id = cursor.lastrowid

                connection.execute(
                    """
                    INSERT INTO profiles
                    (user_id, full_name, phone, role)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, data.full_name,
                     data.phone, "ev_owner")
                )

        return {
            "message": "Registration successful",
            "user_id": user_id,
            "role": "ev_owner",
            "is_verified": False
        }

    except sqlite3.IntegrityError as error:
        if "users.email" in str(error):
            raise HTTPException(
                status_code=409,
                detail="Email already registered"
            )
        raise

from app.core.security import verify_password


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


@router.post("/login")
def login(data: LoginRequest):

    email = data.email.lower()

    with closing(get_connection()) as connection:
        user = connection.execute(
            """
            SELECT users.id,
                   users.email,
                   users.password_hash,
                   users.is_active,
                   users.is_verified,
                   profiles.full_name,
                   profiles.role
            FROM users
            JOIN profiles
                ON users.id = profiles.user_id
            WHERE users.email = ?
            """,
            (email,)
        ).fetchone()

    if (
        not user
        or not user["password_hash"]
        or not verify_password(
            data.password, user["password_hash"]
        )
        or not user["is_active"]
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    return {
        "message": "Credentials verified",
        "user_id": user["id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "role": user["role"],
        "is_verified": bool(user["is_verified"])
    }
