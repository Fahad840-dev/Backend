
from fastapi import FastAPI
from app.api.local_auth import router as auth_router

app = FastAPI(
    title="EV Care API",
    description="EV Care and Smart Mobility Platform",
    version="1.0.0"
)

app.include_router(auth_router)


@app.get("/")
def root():
    return {"message": "Welcome to EV Care API"}


@app.get("/health")
def health():
    return {"status": "healthy"}
