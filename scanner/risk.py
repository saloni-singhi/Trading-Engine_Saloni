import math
import os

from pydantic import BaseModel, Field, PositiveFloat


class Limits(BaseModel, allow_inf_nan=False):
    equity: PositiveFloat = 500000
    risk: float = Field(default=0.005, gt=0, le=0.02)
    min_rr: PositiveFloat = 2


LIMITS = Limits(
    **{k: os.environ[k.upper()] for k in Limits.model_fields if k.upper() in os.environ}
)


def plan(entry, atr, side, lot, fx, spread, limits=LIMITS):
    distance = 2 * atr
    costs = entry * (spread + 0.0006)
    loss = distance + costs
    if not 0 < distance < entry / 4 or not 0 <= spread <= 0.001:
        return None
    rr = (3 * distance - costs) / loss
    units = (
        min(limits.equity * limits.risk / loss, limits.equity / (entry + costs)) / fx
    )
    quantity = math.floor(units / lot) * lot
    if rr < limits.min_rr or quantity <= 0:
        return None
    return {
        "entry": entry,
        "stop": entry - side * distance,
        "targets": [entry + side * distance * r for r in (1, 2, 3)],
        "trail": distance,
        "rr": rr,
        "quantity": quantity,
        "loss": quantity * loss * fx,
        "costs": quantity * costs * fx,
    }
