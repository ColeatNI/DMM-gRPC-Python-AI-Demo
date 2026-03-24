"""FastAPI layer: REST API + static web UI; uses a shared DmmWorker."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import nidmm
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dmm_core import DEFAULT_GRPC_TARGET, ConnectParams, DmmWorker, DmmWorkerError

_STATIC_DIR = Path(__file__).resolve().parent / "static"


class ConnectBody(BaseModel):
    grpc_target: str = Field(default=DEFAULT_GRPC_TARGET)
    resource_name: str
    session_name: str = ""
    option_string: str = ""
    initialization_behavior: str = "AUTO"


class ConditioningBody(BaseModel):
    powerline_hz: float = 60.0
    aperture_time: float = 1.0
    aperture_units: str = "POWER_LINE_CYCLES"
    dc_noise_rejection: str = "AUTO"
    auto_zero: str = "AUTO"
    number_of_averages: Optional[int] = None
    input_resistance_ohm: Optional[float] = None


class MeasureBase(BaseModel):
    function: str = "DC_VOLTS"
    auto_range: bool = False
    range: float = 10.0
    resolution_digits: float = 6.5


class MultipointBody(MeasureBase):
    sample_count: int = 10
    trigger_count: int = 1
    sample_trigger: str = "IMMEDIATE"
    sample_interval_sec: Optional[float] = None


def _measure_dict(m: MeasureBase) -> dict[str, Any]:
    return {
        "function": nidmm.Function[m.function.strip().upper()],
        "auto_range": m.auto_range,
        "range": float(m.range),
        "resolution_digits": float(m.resolution_digits),
    }


def _conditioning_dict(b: ConditioningBody) -> dict[str, Any]:
    return {
        "powerline_hz": b.powerline_hz,
        "aperture_time": b.aperture_time,
        "aperture_units": nidmm.ApertureTimeUnits[b.aperture_units],
        "dc_noise_rejection": nidmm.DCNoiseRejection[b.dc_noise_rejection],
        "auto_zero": nidmm.AutoZero[b.auto_zero],
        "number_of_averages": b.number_of_averages,
        "input_resistance_ohm": b.input_resistance_ohm,
    }


def create_app(worker: DmmWorker) -> FastAPI:
    app = FastAPI(title="NI DMM gRPC remote", version="1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def run_op(op: str, args: dict[str, Any]) -> Any:
        try:
            return worker.submit_sync(op, args)
        except DmmWorkerError as e:
            raise HTTPException(status_code=500, detail=e.traceback_text) from e

    @app.get("/api/meta")
    def api_meta() -> dict[str, Any]:
        return {
            "default_grpc_target": DEFAULT_GRPC_TARGET,
            "functions": sorted(nidmm.Function.__members__.keys()),
            "session_initialization": [m.name for m in nidmm.SessionInitializationBehavior],
            "aperture_time_units": [e.name for e in nidmm.ApertureTimeUnits],
            "dc_noise_rejection": [e.name for e in nidmm.DCNoiseRejection],
            "auto_zero": [e.name for e in nidmm.AutoZero],
            "sample_trigger": [e.name for e in nidmm.SampleTrigger],
        }

    @app.post("/api/connect")
    def api_connect(body: ConnectBody) -> dict[str, str]:
        try:
            behave = nidmm.SessionInitializationBehavior[body.initialization_behavior]
        except KeyError as e:
            raise HTTPException(status_code=400, detail=f"Invalid initialization_behavior: {e}") from e
        p = ConnectParams(
            grpc_target=body.grpc_target.strip(),
            resource_name=body.resource_name.strip(),
            session_name=body.session_name.strip(),
            option_string=body.option_string.strip(),
            initialization_behavior=behave,
        )
        msg = run_op("connect", {"params": p})
        return {"message": str(msg)}

    @app.post("/api/disconnect")
    def api_disconnect() -> dict[str, str]:
        msg = run_op("disconnect", {})
        return {"message": str(msg)}

    @app.get("/api/identity")
    def api_identity() -> dict[str, Any]:
        return run_op("read_identity", {})

    @app.post("/api/conditioning")
    def api_conditioning(body: ConditioningBody) -> dict[str, str]:
        try:
            args = _conditioning_dict(body)
        except KeyError as e:
            raise HTTPException(status_code=400, detail=f"Invalid enum value: {e}") from e
        msg = run_op("apply_session_properties", args)
        return {"message": str(msg)}

    @app.post("/api/measure/single")
    def api_measure_single(body: MeasureBase) -> dict[str, float]:
        try:
            args = _measure_dict(body)
        except KeyError as e:
            raise HTTPException(status_code=400, detail=f"Invalid function: {e}") from e
        value = run_op("measure_single", args)
        return {"value": float(value)}

    @app.post("/api/measure/multipoint")
    def api_measure_multipoint(body: MultipointBody) -> dict[str, list[float]]:
        try:
            args = _measure_dict(body)
            args["sample_count"] = body.sample_count
            args["trigger_count"] = body.trigger_count
            args["sample_trigger"] = nidmm.SampleTrigger[body.sample_trigger]
            args["sample_interval_sec"] = body.sample_interval_sec
        except KeyError as e:
            raise HTTPException(status_code=400, detail=f"Invalid parameter: {e}") from e
        values = run_op("measure_multipoint", args)
        return {"values": values}

    @app.get("/")
    def index_page() -> FileResponse:
        index = _STATIC_DIR / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=404, detail="static/index.html missing")
        return FileResponse(index)

    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    return app
