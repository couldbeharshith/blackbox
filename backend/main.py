from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy import text

from backend.database import database


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine, app.state.sessions = database()
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(title="BLACKBOX Control API", lifespan=lifespan)


@app.get("/healthz")
async def health():
    return {"service": "control", "status": "alive"}


@app.get("/readyz")
def ready(request: Request):
    with request.app.state.sessions() as session:
        session.execute(text("SELECT 1"))
    return {"service": "control", "status": "ready"}
