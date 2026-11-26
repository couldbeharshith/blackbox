import asyncio
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from blackbox.config import INTERNAL_KEY, JWT_SECRET, ORDERS_URL
from blackbox.models import Credentials, Order

DEMO_USERS = {"operator": "blackbox-demo", "observer": "blackbox-demo"}
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=6, limits=httpx.Limits(max_connections=50)) as client:
        app.state.client = client
        yield


app = FastAPI(title="BLACKBOX Gateway", lifespan=lifespan)


@app.get("/healthz")
@app.get("/readyz")
async def health():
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
    try:
        async with asyncio.timeout(8):
            response = await request.app.state.client.post(
                f"{ORDERS_URL}/orders",
                json=order.model_dump(),
                headers={"x-blackbox-key": INTERNAL_KEY, "x-blackbox-user": user},
            )
    except (httpx.RequestError, TimeoutError) as exc:
        raise HTTPException(502, "Order service could not be reached") from exc
    if response.status_code != 202:
        raise HTTPException(response.status_code if 400 <= response.status_code <= 599 else 502,
                            "Order service could not accept the request")
    return response.json()
