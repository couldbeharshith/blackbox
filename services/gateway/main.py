import asyncio
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.trace import get_current_span
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from blackbox.config import INTERNAL_KEY, JWT_SECRET, ORDERS_URL
from blackbox.faults import Faults
from blackbox.models import Credentials, Order
from blackbox.telemetry import Telemetry, set_span_error

DEMO_USERS = {"operator": "blackbox-demo", "observer": "blackbox-demo"}
telemetry = Telemetry("gateway")
faults = Faults("gateway", telemetry)
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=6, limits=httpx.Limits(max_connections=50), trust_env=False) as client:
        HTTPXClientInstrumentor.instrument_client(client, tracer_provider=telemetry.trace_provider,
                                                   meter_provider=telemetry.meter_provider)
        app.state.client = client
        async with faults.lifespan():
            yield


app = FastAPI(title="BLACKBOX Gateway", lifespan=lifespan)


@app.get("/healthz")
async def health():
    return {"service": "gateway", "status": "alive"}


@app.get("/readyz")
async def ready():
    if faults.unready:
        raise HTTPException(503, "Service failure experiment is active")
    return {"service": "gateway", "status": "ready"}


@app.post("/auth/token")
async def issue_token(credentials: Credentials):
    expected = DEMO_USERS.get(credentials.username, "")
    if not expected or not secrets.compare_digest(expected.encode(), credentials.password.encode()):
        raise HTTPException(401, "Invalid demo credentials")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": credentials.username, "iat": now, "exp": now + timedelta(minutes=20), "iss": "blackbox"},
        JWT_SECRET,
        algorithm="HS256",
    )
    return {"access_token": token, "token_type": "bearer", "expires_in": 1200}


def authenticated_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    unauthorized = HTTPException(401, "A valid demo token is required", {"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials, JWT_SECRET, algorithms=["HS256"], issuer="blackbox",
            options={"require": ["sub", "exp", "iss"]},
        )
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc
    if claims["sub"] not in DEMO_USERS:
        raise unauthorized
    return claims["sub"]


@app.post("/orders", status_code=202)
async def create_order(order: Order, request: Request, user: str = Depends(authenticated_user)):
    with telemetry.tracer.start_as_current_span("gateway.route_order"):
        await faults.apply(http=True)
        return await route_order(order, request, user)


async def route_order(order: Order, request: Request, user: str):
    try:
        async with asyncio.timeout(8):
            response = await request.app.state.client.post(
                f"{ORDERS_URL}/orders",
                json=order.model_dump(),
                headers={"x-blackbox-key": INTERNAL_KEY, "x-blackbox-user": user},
            )
    except (httpx.RequestError, TimeoutError) as exc:
        get_current_span().record_exception(exc)
        set_span_error(get_current_span(), "Order service unreachable")
        raise HTTPException(502, "Order service could not be reached") from exc
    get_current_span().set_attribute("http.response.status_code", response.status_code)
    if response.status_code != 202:
        set_span_error(get_current_span(), "Order rejected")
        raise HTTPException(response.status_code if 400 <= response.status_code <= 599 else 502,
                            "Order service could not accept the request")
    return response.json()


telemetry.instrument(app)
