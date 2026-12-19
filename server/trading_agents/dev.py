"""Test-only controls, off unless `[dev] market_controls = true` (fixtures market only).

`POST /api/dev/market {"cutoff": "YYYY-MM-DD"}` moves the fixture market's last day and wakes the
refresher, so an end-to-end test can watch a real refresh reach the browser over /ws. It is left
out of the OpenAPI document: it is not part of the API contract.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class MarketCutoff(BaseModel):
    cutoff: dt.date


def add_market_controls(app: FastAPI, refresher: Any) -> None:
    @app.post('/api/dev/market', include_in_schema=False)
    async def move_market(body: MarketCutoff) -> JSONResponse:
        refresher.market.cutoff = body.cutoff
        refresher.wake()  # async handler: runs on the event loop, like the refresher
        return JSONResponse({'cutoff': body.cutoff.isoformat()}, status_code=202)
