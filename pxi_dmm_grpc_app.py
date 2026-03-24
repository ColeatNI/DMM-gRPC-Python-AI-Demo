"""
NI PXI/e DMM control via NI gRPC Device Server and nidmm.

- Local desktop UI (Tkinter, default): run with no arguments.
- Web remote UI + REST API: ``--web`` (optionally together with ``--gui``).

Requires: NI-DMM runtime, NI gRPC Device Server, ``pip install -r requirements.txt``.
"""

from __future__ import annotations

import argparse
import queue
import socket
import threading
from typing import Any, Optional

import nidmm
import tkinter as tk
from tkinter import messagebox, ttk

from dmm_core import DEFAULT_GRPC_TARGET, ConnectParams, DmmWorker

# Dark palette (ttk clam + tk.Text); tuned for Windows/Linux.
_DARK = {
    "bg": "#252526",
    "panel": "#2d2d30",
    "fg": "#cccccc",
    "fg_dim": "#858585",
    "input": "#3c3c3c",
    "text_bg": "#1e1e1e",
    "text_fg": "#d4d4d4",
    "select_bg": "#264f78",
    "select_fg": "#ffffff",
    "accent": "#0e639c",
    "btn": "#3c3c3c",
    "btn_active": "#505050",
    "btn_pressed": "#2a2a2a",
}


def apply_dark_theme(root: tk.Tk) -> None:
    """Apply dark styling to the root window, ttk widgets, and register Text() options."""
    c = _DARK
    root.configure(bg=c["bg"])
    root.option_add("*Dialog.msg.background", c["panel"])
    root.option_add("*Dialog.msg.foreground", c["fg"])
    root.option_add("*Dialog.dtl.background", c["panel"])
    root.option_add("*Dialog.dtl.foreground", c["fg"])

    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure(".", background=c["bg"], foreground=c["fg"])
    style.configure("TFrame", background=c["bg"])
    style.configure("TLabel", background=c["bg"], foreground=c["fg"])
    style.configure("TLabelframe", background=c["panel"], foreground=c["fg"])
    style.configure("TLabelframe.Label", background=c["panel"], foreground=c["fg"])

    style.configure(
        "TButton",
        background=c["btn"],
        foreground=c["fg"],
        borderwidth=1,
        focusthickness=1,
        focuscolor=c["accent"],
        padding=(10, 4),
    )
    style.map(
        "TButton",
        background=[("active", c["btn_active"]), ("pressed", c["btn_pressed"])],
        foreground=[("disabled", c["fg_dim"])],
    )

    style.configure(
        "TEntry",
        fieldbackground=c["input"],
        foreground=c["fg"],
        insertcolor=c["fg"],
        bordercolor=c["panel"],
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", c["input"]), ("readonly", c["input"])],
        foreground=[("disabled", c["fg_dim"])],
    )

    style.configure(
        "TCombobox",
        fieldbackground=c["input"],
        background=c["btn"],
        foreground=c["fg"],
        arrowcolor=c["fg"],
        bordercolor=c["panel"],
        padding=2,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", c["input"]), ("disabled", c["panel"])],
        selectbackground=[("readonly", c["accent"])],
        selectforeground=[("readonly", c["select_fg"])],
    )

    style.configure(
        "TCheckbutton",
        background=c["bg"],
        foreground=c["fg"],
        focuscolor=c["bg"],
    )
    style.map(
        "TCheckbutton",
        background=[("active", c["bg"])],
        indicatorcolor=[("selected", c["accent"]), ("!selected", c["input"])],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=c["btn"],
        troughcolor=c["bg"],
        bordercolor=c["bg"],
        arrowcolor=c["fg"],
        darkcolor=c["panel"],
        lightcolor=c["panel"],
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", c["btn_active"]), ("pressed", c["btn_pressed"])],
    )

    root._dark_text_opts = {
        "bg": c["text_bg"],
        "fg": c["text_fg"],
        "insertbackground": c["text_fg"],
        "selectbackground": c["select_bg"],
        "selectforeground": c["select_fg"],
        "highlightthickness": 0,
        "relief": "flat",
        "borderwidth": 0,
    }


def _text_widget_kwargs(master: tk.Misc) -> dict[str, Any]:
    return dict(getattr(master, "_dark_text_opts", {}))


class DmmGrpcApp(ttk.Frame):
    def __init__(self, master: tk.Tk, worker: Optional[DmmWorker] = None) -> None:
        super().__init__(master, padding=8)
        self.master.title("NI PXI DMM — gRPC (nidmm)")
        self.master.minsize(720, 640)
        self.grid(row=0, column=0, sticky="nsew")
        master.grid_rowconfigure(0, weight=1)
        master.grid_columnconfigure(0, weight=1)

        if worker is None:
            self._result_q: queue.Queue[tuple[str, Any]] = queue.Queue()
            self._worker = DmmWorker(self._result_q)
            self._worker.start()
        else:
            if worker.reply_queue is None:
                raise ValueError("Tk UI requires DmmWorker(reply_queue=Queue()).")
            self._worker = worker
            self._result_q = worker.reply_queue

        self._build_connection()
        self._build_measurement()
        self._build_timing()
        self._build_acquire()
        self._build_log()

        self.after(100, self._poll_worker_replies)

    def _build_connection(self) -> None:
        lf = ttk.Labelframe(self, text="Connection (gRPC Device Server)", padding=6)
        lf.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.grid_columnconfigure(0, weight=1)

        ttk.Label(lf, text="gRPC target (host:port)").grid(row=0, column=0, sticky="w")
        self.var_grpc_target = tk.StringVar(value=DEFAULT_GRPC_TARGET)
        ttk.Entry(lf, textvariable=self.var_grpc_target, width=32).grid(
            row=0, column=1, sticky="ew", padx=4
        )

        ttk.Label(lf, text="Resource name").grid(row=1, column=0, sticky="w")
        self.var_resource = tk.StringVar(value="PXI1Slot2")
        ttk.Entry(lf, textvariable=self.var_resource, width=32).grid(
            row=1, column=1, sticky="ew", padx=4
        )

        ttk.Label(lf, text="Session name (optional)").grid(row=2, column=0, sticky="w")
        self.var_sess_name = tk.StringVar(value="tk_dmm_session")
        ttk.Entry(lf, textvariable=self.var_sess_name, width=32).grid(
            row=2, column=1, sticky="ew", padx=4
        )

        ttk.Label(lf, text="Init behavior").grid(row=3, column=0, sticky="w")
        self.var_init_behave = tk.StringVar(
            value=nidmm.SessionInitializationBehavior.AUTO.name
        )
        behaviors = [m.name for m in nidmm.SessionInitializationBehavior]
        ttk.Combobox(
            lf,
            textvariable=self.var_init_behave,
            values=behaviors,
            state="readonly",
            width=30,
        ).grid(row=3, column=1, sticky="ew", padx=4)

        ttk.Label(lf, text="Option string (simulate, driver setup, …)").grid(
            row=4, column=0, sticky="nw"
        )
        self.txt_options = tk.Text(
            lf, height=2, width=40, wrap="word", **_text_widget_kwargs(self.master)
        )
        self.txt_options.grid(row=4, column=1, sticky="ew", padx=4)
        lf.grid_columnconfigure(1, weight=1)

        bf = ttk.Frame(lf)
        bf.grid(row=5, column=0, columnspan=2, pady=(6, 0))
        ttk.Button(bf, text="Connect", command=self._on_connect).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(bf, text="Disconnect", command=self._on_disconnect).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(bf, text="Read identity", command=self._on_read_identity).pack(
            side=tk.LEFT
        )

        self.lbl_identity = ttk.Label(lf, text="Identity: (not connected)")
        self.lbl_identity.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def _build_measurement(self) -> None:
        lf = ttk.Labelframe(self, text="Measurement function", padding=6)
        lf.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(lf, text="Function").grid(row=0, column=0, sticky="w")
        fn_names = sorted(nidmm.Function.__members__.keys())
        self.var_function = tk.StringVar(value="DC_VOLTS")
        ttk.Combobox(
            lf,
            textvariable=self.var_function,
            values=fn_names,
            width=36,
        ).grid(row=0, column=1, sticky="ew", padx=4)

        self.var_auto_range = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf, text="Auto range (NI-DMM ON)", variable=self.var_auto_range).grid(
            row=1, column=0, sticky="w"
        )

        ttk.Label(lf, text="Range (abs max, same unit as function)").grid(
            row=2, column=0, sticky="w"
        )
        self.var_range = tk.StringVar(value="10.0")
        self.ent_range = ttk.Entry(lf, textvariable=self.var_range, width=18)
        self.ent_range.grid(row=2, column=1, sticky="w", padx=4)

        ttk.Label(lf, text="Resolution (digits)").grid(row=3, column=0, sticky="w")
        self.var_digits = tk.StringVar(value="6.5")
        ttk.Entry(lf, textvariable=self.var_digits, width=18).grid(
            row=3, column=1, sticky="w", padx=4
        )

        lf.grid_columnconfigure(1, weight=1)

        self.var_auto_range.trace_add("write", self._toggle_range_state)
        self._toggle_range_state()

    def _toggle_range_state(self, *_: Any) -> None:
        st = "disabled" if self.var_auto_range.get() else "normal"
        self.ent_range.configure(state=st)

    def _build_timing(self) -> None:
        lf = ttk.Labelframe(self, text="Timing, noise, input conditioning", padding=6)
        lf.grid(row=2, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(lf, text="Power line (Hz)").grid(row=0, column=0, sticky="w")
        self.var_plf = tk.StringVar(value="60")
        ttk.Combobox(
            lf,
            textvariable=self.var_plf,
            values=("50", "60"),
            width=10,
            state="readonly",
        ).grid(row=0, column=1, sticky="w", padx=4)

        ttk.Label(lf, text="Aperture time").grid(row=1, column=0, sticky="w")
        self.var_aperture = tk.StringVar(value="1.0")
        ttk.Entry(lf, textvariable=self.var_aperture, width=12).grid(
            row=1, column=1, sticky="w", padx=4
        )

        ttk.Label(lf, text="Aperture units").grid(row=2, column=0, sticky="w")
        self.var_ap_units = tk.StringVar(value=nidmm.ApertureTimeUnits.POWER_LINE_CYCLES.name)
        ttk.Combobox(
            lf,
            textvariable=self.var_ap_units,
            values=[e.name for e in nidmm.ApertureTimeUnits],
            state="readonly",
            width=26,
        ).grid(row=2, column=1, sticky="w", padx=4)

        ttk.Label(lf, text="DC noise rejection").grid(row=3, column=0, sticky="w")
        self.var_dc_noise = tk.StringVar(value=nidmm.DCNoiseRejection.AUTO.name)
        ttk.Combobox(
            lf,
            textvariable=self.var_dc_noise,
            values=[e.name for e in nidmm.DCNoiseRejection],
            state="readonly",
            width=26,
        ).grid(row=3, column=1, sticky="w", padx=4)

        ttk.Label(lf, text="Auto zero").grid(row=4, column=0, sticky="w")
        self.var_auto_zero = tk.StringVar(value=nidmm.AutoZero.AUTO.name)
        ttk.Combobox(
            lf,
            textvariable=self.var_auto_zero,
            values=[e.name for e in nidmm.AutoZero],
            state="readonly",
            width=26,
        ).grid(row=4, column=1, sticky="w", padx=4)

        ttk.Label(lf, text="Number of averages (optional)").grid(row=5, column=0, sticky="w")
        self.var_num_avg = tk.StringVar(value="")
        ttk.Entry(lf, textvariable=self.var_num_avg, width=12).grid(
            row=5, column=1, sticky="w", padx=4
        )

        ttk.Label(lf, text="Input resistance (Ω, blank = leave driver default)").grid(
            row=6, column=0, sticky="w"
        )
        self.var_input_r = tk.StringVar(value="")
        ttk.Entry(lf, textvariable=self.var_input_r, width=18).grid(
            row=6, column=1, sticky="w", padx=4
        )

        ttk.Button(lf, text="Apply conditioning to session", command=self._on_apply_timing).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )

        lf.grid_columnconfigure(1, weight=1)

    def _build_acquire(self) -> None:
        lf = ttk.Labelframe(self, text="Acquire", padding=6)
        lf.grid(row=3, column=0, sticky="ew", pady=(0, 6))

        ttk.Button(lf, text="Single read", command=self._on_single_read).pack(
            side=tk.LEFT, padx=(0, 6)
        )

        mf = ttk.Frame(lf)
        mf.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(mf, text="Multipoint samples").grid(row=0, column=0, sticky="w")
        self.var_m_samples = tk.StringVar(value="10")
        ttk.Entry(mf, textvariable=self.var_m_samples, width=8).grid(
            row=0, column=1, padx=4
        )
        ttk.Label(mf, text="Trigger count").grid(row=0, column=2, sticky="w", padx=(12, 0))
        self.var_m_triggers = tk.StringVar(value="1")
        ttk.Entry(mf, textvariable=self.var_m_triggers, width=8).grid(
            row=0, column=3, padx=4
        )

        ttk.Label(mf, text="Sample trigger").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.var_sample_trig = tk.StringVar(value=nidmm.SampleTrigger.IMMEDIATE.name)
        ttk.Combobox(
            mf,
            textvariable=self.var_sample_trig,
            values=[e.name for e in nidmm.SampleTrigger],
            state="readonly",
            width=22,
        ).grid(row=1, column=1, columnspan=2, sticky="w", padx=4, pady=(4, 0))

        ttk.Label(mf, text="Sample interval (s, blank=auto)").grid(
            row=2, column=0, sticky="w", pady=(4, 0)
        )
        self.var_sample_ivl = tk.StringVar(value="")
        ttk.Entry(mf, textvariable=self.var_sample_ivl, width=10).grid(
            row=2, column=1, sticky="w", padx=4, pady=(4, 0)
        )

        ttk.Button(mf, text="Read multipoint", command=self._on_multipoint).grid(
            row=2, column=2, columnspan=2, sticky="e", pady=(4, 0), padx=(12, 0)
        )

    def _build_log(self) -> None:
        lf = ttk.Labelframe(self, text="Log", padding=6)
        lf.grid(row=4, column=0, sticky="nsew", pady=(0, 0))
        self.grid_rowconfigure(4, weight=1)

        self.txt_log = tk.Text(
            lf, height=12, wrap="word", **_text_widget_kwargs(self.master)
        )
        self.txt_log.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(lf, command=self.txt_log.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.txt_log["yscrollcommand"] = sb.set
        lf.grid_rowconfigure(0, weight=1)
        lf.grid_columnconfigure(0, weight=1)

    def _log(self, msg: str) -> None:
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)

    def _poll_worker_replies(self) -> None:
        try:
            while True:
                kind, payload = self._result_q.get_nowait()
                if kind == "ok":
                    self._on_async_ok(payload)
                else:
                    self._log(payload.rstrip())
                    messagebox.showerror("DMM error", "Operation failed — see Log.")
        except queue.Empty:
            pass
        self.after(100, self._poll_worker_replies)

    def _on_async_ok(self, payload: Any) -> None:
        if payload is None:
            return
        if isinstance(payload, str):
            self._log(payload)
            if payload.startswith("Disconnected"):
                self.lbl_identity.configure(text="Identity: (not connected)")
            return
        if isinstance(payload, dict) and "model" in payload:
            self.lbl_identity.configure(
                text=(
                    f"Identity: {payload.get('manufacturer','')} "
                    f"{payload.get('model','')} SN {payload.get('serial','')} — "
                    f"{payload.get('resource','')}"
                )
            )
            self._log(
                f"Identity: {payload.get('manufacturer')} / {payload.get('model')} / "
                f"{payload.get('serial')} / FW {payload.get('firmware')}"
            )
        elif isinstance(payload, float):
            self._log(f"Reading: {payload:g}")
        elif isinstance(payload, list):
            preview = payload[:16]
            extra = "" if len(payload) <= 16 else f" … (+{len(payload) - 16} more)"
            self._log("Multipoint: " + ", ".join(f"{x:g}" for x in preview) + extra)

    def _connect_params(self) -> ConnectParams:
        behave = nidmm.SessionInitializationBehavior[self.var_init_behave.get()]
        return ConnectParams(
            grpc_target=self.var_grpc_target.get().strip(),
            resource_name=self.var_resource.get().strip(),
            session_name=self.var_sess_name.get().strip(),
            option_string=self.txt_options.get("1.0", tk.END).strip(),
            initialization_behavior=behave,
        )

    def _submit(self, op: str, args: dict[str, Any]) -> None:
        self._worker.submit(op, args)

    def _on_connect(self) -> None:
        self._submit("connect", {"params": self._connect_params()})

    def _on_disconnect(self) -> None:
        self._submit("disconnect", {})

    def _on_read_identity(self) -> None:
        self._submit("read_identity", {})

    def _parse_optional_int(self, s: str) -> Optional[int]:
        t = s.strip()
        if not t:
            return None
        return int(t)

    def _parse_optional_float(self, s: str) -> Optional[float]:
        t = s.strip()
        if not t:
            return None
        return float(t)

    def _on_apply_timing(self) -> None:
        args = {
            "powerline_hz": float(self.var_plf.get()),
            "aperture_time": float(self.var_aperture.get()),
            "aperture_units": nidmm.ApertureTimeUnits[self.var_ap_units.get()],
            "dc_noise_rejection": nidmm.DCNoiseRejection[self.var_dc_noise.get()],
            "auto_zero": nidmm.AutoZero[self.var_auto_zero.get()],
            "number_of_averages": self._parse_optional_int(self.var_num_avg.get()),
            "input_resistance_ohm": self._parse_optional_float(self.var_input_r.get()),
        }
        self._submit("apply_session_properties", args)

    def _measure_args(self) -> dict[str, Any]:
        fn = nidmm.Function[self.var_function.get().strip().upper()]
        return {
            "function": fn,
            "auto_range": self.var_auto_range.get(),
            "range": float(self.var_range.get()),
            "resolution_digits": float(self.var_digits.get()),
        }

    def _on_single_read(self) -> None:
        self._submit("measure_single", self._measure_args())

    def _on_multipoint(self) -> None:
        args = self._measure_args()
        args["sample_count"] = int(self.var_m_samples.get())
        args["trigger_count"] = int(self.var_m_triggers.get())
        args["sample_trigger"] = nidmm.SampleTrigger[self.var_sample_trig.get()]
        args["sample_interval_sec"] = self._parse_optional_float(self.var_sample_ivl.get())
        self._submit("measure_multipoint", args)


def _lan_ipv4() -> Optional[str]:
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        return None


def _print_web_urls_at_start(host: str, port: int) -> None:
    """Print the browser URLs as soon as the app starts (before the server binds)."""
    local_url = f"http://127.0.0.1:{port}/"
    print()
    print("=" * 62)
    print("  NI DMM Web UI — open one of these in your browser:")
    print(f"    This PC:          {local_url}")
    if host in ("0.0.0.0", ""):
        lip = _lan_ipv4()
        if lip:
            print(f"    Phone / same LAN: http://{lip}:{port}/")
        else:
            print(f"    Phone / same LAN: http://<PC-IPv4-from-ipconfig>:{port}/")
    else:
        print(f"    Bound host:       http://{host}:{port}/")
    print(f"  (Listen address {host!r} is not a URL; use the links above.)")
    print("=" * 62)
    print(f"  Tip: allow Python through Windows Firewall for TCP port {port} if needed.")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="NI PXI DMM over gRPC — local Tk UI and/or web remote."
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Serve FastAPI + browser UI (uvicorn).",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open Tk desktop UI (default when --web is not set).",
    )
    parser.add_argument("--web-host", default="0.0.0.0", help="Bind address for --web")
    parser.add_argument("--web-port", type=int, default=8000, help="Port for --web")
    args = parser.parse_args()

    run_web = args.web
    run_gui = (not args.web) or args.gui

    if run_web:
        _print_web_urls_at_start(args.web_host, args.web_port)

    result_q: Optional[queue.Queue[tuple[str, Any]]] = (
        queue.Queue() if run_gui else None
    )
    worker = DmmWorker(result_q)
    worker.start()

    uvicorn_server = None
    if run_web:
        import uvicorn

        from dmm_web import create_app

        app = create_app(worker)
        config = uvicorn.Config(
            app, host=args.web_host, port=args.web_port, log_level="info"
        )
        uvicorn_server = uvicorn.Server(config)

    if run_web and run_gui:
        threading.Thread(target=uvicorn_server.run, daemon=True).start()
    elif run_web:
        try:
            uvicorn_server.run()
        finally:
            worker.stop()
        return

    if run_gui:
        root = tk.Tk()
        apply_dark_theme(root)
        grpc_app = DmmGrpcApp(root, worker=worker)

        def on_quit() -> None:
            if uvicorn_server is not None:
                uvicorn_server.should_exit = True
            grpc_app._worker.stop()
            root.destroy()

        root.protocol("WM_DELETE_WINDOW", on_quit)
        root.mainloop()


if __name__ == "__main__":
    main()
