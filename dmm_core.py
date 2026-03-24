"""
Shared NI-DMM gRPC session logic for local (Tk) and web UIs.

One DmmWorker thread owns nidmm.Session; use submit() for async (Tk) or
submit_sync() for blocking (HTTP handlers).
"""

from __future__ import annotations

import queue
import threading
import traceback
from dataclasses import dataclass
from typing import Any, Optional

import grpc
import nidmm
from hightime import timedelta as ht_timedelta

DEFAULT_GRPC_TARGET = "localhost:31763"


class DmmWorkerError(Exception):
    """Raised by submit_sync when the worker reports an exception."""

    def __init__(self, traceback_text: str) -> None:
        self.traceback_text = traceback_text
        super().__init__(traceback_text)


@dataclass
class ConnectParams:
    grpc_target: str
    resource_name: str
    session_name: str
    option_string: str
    initialization_behavior: nidmm.SessionInitializationBehavior


class _Shutdown:
    pass


class DmmWorker(threading.Thread):
    """Single worker thread that owns the nidmm.Session (gRPC-safe sequencing)."""

    def __init__(self, reply_queue: Optional["queue.Queue[tuple[str, Any]]"] = None) -> None:
        super().__init__(daemon=True)
        self.reply_queue = reply_queue
        self._cmd_q: queue.Queue[Any] = queue.Queue()
        self._session: Optional[nidmm.Session] = None
        self._channel: Optional[grpc.Channel] = None

    def submit(self, op: str, args: dict[str, Any]) -> None:
        """Queue a command; result is delivered to ``reply_queue`` when no sync waiter is used."""
        self._cmd_q.put((op, args))

    def submit_sync(self, op: str, args: dict[str, Any], timeout: float = 120.0) -> Any:
        """Run a command and block until the worker returns or times out."""
        sync_q: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=1)
        self._cmd_q.put((op, args, sync_q))
        kind, payload = sync_q.get(timeout=timeout)
        if kind == "err":
            raise DmmWorkerError(payload)
        return payload

    def stop(self) -> None:
        self._cmd_q.put(_Shutdown())

    def run(self) -> None:
        while True:
            cmd = self._cmd_q.get()
            if isinstance(cmd, _Shutdown):
                self._close_session_quietly()
                return

            sync_q: Optional[queue.Queue[tuple[str, Any]]] = None
            if len(cmd) == 3:
                op, args, sync_q = cmd
            else:
                op, args = cmd

            try:
                result = self._dispatch((op, args))
                if sync_q is not None:
                    sync_q.put(("ok", result))
                elif self.reply_queue is not None:
                    self.reply_queue.put(("ok", result))
            except Exception:
                tb = traceback.format_exc()
                if sync_q is not None:
                    sync_q.put(("err", tb))
                elif self.reply_queue is not None:
                    self.reply_queue.put(("err", tb))

    def _close_session_quietly(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None
        if self._channel is not None:
            try:
                self._channel.close()
            except Exception:
                pass
            self._channel = None

    def _require_session(self) -> nidmm.Session:
        if self._session is None:
            raise RuntimeError("Not connected — use Connect first.")
        return self._session

    def _dispatch(self, cmd: tuple[str, dict[str, Any]]) -> Any:
        op, args = cmd
        if op == "connect":
            self._close_session_quietly()
            p = args["params"]
            self._channel = grpc.insecure_channel(p.grpc_target)
            grpc_opts = nidmm.GrpcSessionOptions(
                grpc_channel=self._channel,
                session_name=p.session_name,
                initialization_behavior=p.initialization_behavior,
            )
            self._session = nidmm.Session(
                resource_name=p.resource_name,
                options=p.option_string or "",
                grpc_options=grpc_opts,
            )
            return "Connected (nidmm session open on gRPC server)."
        if op == "disconnect":
            self._close_session_quietly()
            return "Disconnected and channel closed."
        if op == "read_identity":
            s = self._require_session()
            return {
                "manufacturer": s.instrument_manufacturer,
                "model": s.instrument_model,
                "serial": s.serial_number,
                "firmware": s.instrument_firmware_revision,
                "resource": s.io_resource_descriptor,
            }
        if op == "apply_session_properties":
            self._apply_session_properties(args)
            return "Applied timing / conditioning properties to the session."
        if op == "measure_single":
            return self._measure_single(args)
        if op == "measure_multipoint":
            return self._measure_multipoint(args)
        raise ValueError(f"Unknown op: {op}")

    def _apply_session_properties(self, args: dict[str, Any]) -> None:
        s = self._require_session()
        s.powerline_freq = float(args["powerline_hz"])
        s.aperture_time = float(args["aperture_time"])
        s.aperture_time_units = args["aperture_units"]
        s.dc_noise_rejection = args["dc_noise_rejection"]
        s.auto_zero = args["auto_zero"]
        if args.get("number_of_averages") is not None:
            s.number_of_averages = int(args["number_of_averages"])
        ir = args.get("input_resistance_ohm")
        if ir is not None:
            s.input_resistance = float(ir)

    def _resolve_range(self, args: dict[str, Any]) -> float:
        if args.get("auto_range"):
            return -1.0
        return float(args["range"])

    def _measure_single(self, args: dict[str, Any]) -> float:
        s = self._require_session()
        fn = args["function"]
        rng = self._resolve_range(args)
        digits = float(args["resolution_digits"])
        s.configure_measurement_digits(
            measurement_function=fn,
            range=rng,
            resolution_digits=digits,
        )
        return float(s.read())

    def _measure_multipoint(self, args: dict[str, Any]) -> list[float]:
        s = self._require_session()
        fn = args["function"]
        rng = self._resolve_range(args)
        digits = float(args["resolution_digits"])
        s.configure_measurement_digits(
            measurement_function=fn,
            range=rng,
            resolution_digits=digits,
        )
        st = args.get("sample_trigger") or nidmm.SampleTrigger.IMMEDIATE
        interval_sec = args.get("sample_interval_sec")
        if interval_sec is None:
            sample_interval = ht_timedelta(seconds=-1)
        else:
            sample_interval = ht_timedelta(seconds=float(interval_sec))
        s.configure_multi_point(
            trigger_count=int(args["trigger_count"]),
            sample_count=int(args["sample_count"]),
            sample_trigger=st,
            sample_interval=sample_interval,
        )
        arr = s.read_multi_point(array_size=int(args["sample_count"]))
        return [float(x) for x in arr]
