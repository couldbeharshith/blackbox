import asyncio
import os
import random
import time
from collections import deque
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, select

from backend.database import DemoReceipt, Setting
from blackbox.config import DEMO, GATEWAY_URL

PROFILES = {
    "off": {"label": "Off", "description": "Pause simulated traffic."},
    "steady": {"label": "Steady", "description": "Three requests per batch with occasional invalid orders and tokens."},
    "bursty": {"label": "Bursty", "description": "Up to twelve concurrent requests during periodic bursts."},
    "concurrent": {"label": "High concurrency", "description": "Up to eighteen concurrent requests per batch."},
}
Profile = Literal["off", "steady", "bursty", "concurrent"]
Scenario = Literal["valid", "invalid_order", "invalid_token"]
router = APIRouter(prefix="/api")
RECEIPT_LIMIT = 20


class ChangeProfile(BaseModel):
    profile: Profile


class DemoRequest(BaseModel):
    scenario: Scenario = "valid"


class Traffic:
    def __init__(self, client, sessions):
        self.client = client
        self.sessions = sessions
        self.mode = "off"
        self.token = None
        self.token_until = 0.0
        self.token_lock = asyncio.Lock()
        self.manual_slots = asyncio.Semaphore(4)
        with sessions() as session:
            receipts = session.scalars(select(DemoReceipt.data).order_by(DemoReceipt.id.desc()).limit(RECEIPT_LIMIT))
            self.events = deque(receipts, maxlen=RECEIPT_LIMIT)
            if DEMO:
                setting = session.get(Setting, "traffic_profile")
                configured = setting.value if setting else os.getenv("BLACKBOX_TRAFFIC_PROFILE", "off")
                self.mode = configured if configured in PROFILES else "off"

    def set_profile(self, profile):
        if profile != "off" and not DEMO:
            raise HTTPException(403, "Set BLACKBOX_DEMO=true to enable continuous traffic")
        with self.sessions() as session:
            session.merge(Setting(key="traffic_profile", value=profile))
            session.commit()
        self.mode = profile

    async def access_token(self):
        async with self.token_lock:
            if self.token and time.monotonic() < self.token_until:
                return self.token
            response = await self.client.post(f"{GATEWAY_URL}/auth/token", timeout=4, json={
                "username": "operator", "password": "blackbox-demo",
            })
            response.raise_for_status()
            self.token = response.json()["access_token"]
            self.token_until = time.monotonic() + 1080
            return self.token

    async def send(self, scenario, source):
        started = time.perf_counter()
        result = {"scenario": scenario, "source": source, "time": time.time(),
                  "status": None, "trace_id": None, "order_id": None, "error": None}
        try:
            token = "invalid-demo-token" if scenario == "invalid_token" else await self.access_token()
            response = await self.client.post(
                f"{GATEWAY_URL}/orders", timeout=9,
                headers={"Authorization": f"Bearer {token}"},
                json={"product": random.choice(("relay", "sensor", "switch")),
                      "quantity": 0 if scenario == "invalid_order" else random.randint(1, 4)},
            )
            result["status"] = response.status_code
            result["trace_id"] = response.headers.get("x-blackbox-trace")
            if response.status_code == 202:
                result["order_id"] = response.json().get("order_id")
        except (httpx.HTTPError, KeyError, ValueError):
            result["error"] = "Gateway did not complete the request"
        result["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        if source == "manual":
            with self.sessions() as session:
                session.add(DemoReceipt(data=result))
                session.flush()
                recent = select(DemoReceipt.id).order_by(DemoReceipt.id.desc()).limit(RECEIPT_LIMIT)
                session.execute(delete(DemoReceipt).where(DemoReceipt.id.not_in(recent)))
                session.commit()
        self.events.appendleft(result)
        return result

    async def run(self):
        tick = 0
        while True:
            profile = self.mode
            size = {"off": 0, "steady": 3, "bursty": 12 if tick % 8 in (0, 1) else 1, "concurrent": 18}[profile]
            if size:
                await asyncio.gather(*(self.send(random.choices(
                    ("valid", "invalid_order", "invalid_token"), weights=(94, 3, 3),
                )[0], profile) for _ in range(size)))
            tick += 1
            await asyncio.sleep(1)

    def state(self):
        return {"profile": self.mode, "enabled": DEMO, "profiles": PROFILES, "events": list(self.events)}


@router.get("/traffic")
async def get_traffic(request: Request):
    return request.app.state.traffic.state()


@router.post("/traffic")
async def change_traffic(payload: ChangeProfile, request: Request):
    traffic = request.app.state.traffic
    traffic.set_profile(payload.profile)
    return traffic.state()


@router.post("/requests")
async def send_request(payload: DemoRequest, request: Request):
    traffic = request.app.state.traffic
    if traffic.manual_slots.locked():
        raise HTTPException(429, "Wait for an in-flight demo request")
    async with traffic.manual_slots:
        return await traffic.send(payload.scenario, "manual")
