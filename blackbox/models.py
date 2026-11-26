from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product: Literal["relay", "sensor", "switch"]
    quantity: int = Field(ge=1, le=25, strict=True)


class OrderEvent(Order):
    order_id: UUID
    user: str
    created_at: datetime
