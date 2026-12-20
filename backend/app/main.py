from fastapi import FastAPI
<<<<<<< Updated upstream
from fastapi.middleware.cors import CORSMiddleware
from app.api.local_auth import router as auth_router
from app.api.firebase_auth import router as firebase_auth_router
from app.api.garage import router as garage_router
from app.api.emergency import router as emergency_router
=======

from app.api.local_auth import router as auth_router
from app.api.mechanic_requests import router as mechanic_router
>>>>>>> Stashed changes

app = FastAPI(
    title="EV Care API",
    description="EV Care and Smart Mobility Platform",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router)
<<<<<<< Updated upstream
app.include_router(firebase_auth_router)
app.include_router(garage_router)
app.include_router(emergency_router)
=======
app.include_router(mechanic_router)
>>>>>>> Stashed changes


@app.get("/")
def root():
    return {"message": "Welcome to EV Care API"}


@app.get("/health")
def health():
    return {"status": "healthy"}