import asyncio

import httpx
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy import text

from backend.database import database
from backend.experiments import Experiments, router as experiment_router
from backend.infrastructure import Infrastructure
from backend.telemetry_api import router as telemetry_router
from backend.traffic import Traffic, router as traffic_router
from blackbox.telemetry import Telemetry

telemetry = Telemetry("control")


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine, app.state.sessions = database()
    try:
        async with httpx.AsyncClient(timeout=4, limits=httpx.Limits(max_connections=40), trust_env=False) as http:
            app.state.http = http
            infra = app.state.infra = Infrastructure(http, telemetry)
            experiments = app.state.experiments = Experiments(http, app.state.sessions, infra, telemetry)
            traffic = app.state.traffic = Traffic(http, app.state.sessions)
            tasks = [asyncio.create_task(task) for task in (infra.run(), experiments.run(), traffic.run())]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await infra.close()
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


@app.get("/api/infrastructure")
async def infrastructure(request: Request):
    return request.app.state.infra.snapshot


app.include_router(telemetry_router)
app.include_router(experiment_router)
app.include_router(traffic_router)
telemetry.instrument(app)
