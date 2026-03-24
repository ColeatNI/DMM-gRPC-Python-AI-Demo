# NI PXI DMM — gRPC control (Tk + web)

Python tools to control an NI PXI/PXIe digital multimeter through the **NI gRPC Device Server** using **`nidmm`**. Includes a **Tkinter** desktop UI and an optional **FastAPI** web UI for the same session.

## Prerequisites

- NI-DMM runtime and NI gRPC Device Server reachable from this machine (default gRPC port **31763**).
- Python 3.10+ recommended.

## Install

```bash
cd "NI DMM"
python -m pip install -r requirements.txt
```

## Run

| Mode | Command |
|------|---------|
| Desktop UI only | `python pxi_dmm_grpc_app.py` |
| Web API + browser UI | `python pxi_dmm_grpc_app.py --web` |
| Both (shared session) | `python pxi_dmm_grpc_app.py --web --gui` |

With `--web`, the console prints **browser URLs**. Use `http://127.0.0.1:<port>/` on the PC or `http://<PC-LAN-IPv4>:<port>/` from a phone on the same network — not `http://0.0.0.0:...`.

Optional: `--web-host`, `--web-port` (defaults: `0.0.0.0`, `8000`).

## Project layout

| File | Role |
|------|------|
| `pxi_dmm_grpc_app.py` | Entry point, Tk UI, dark theme, CLI |
| `dmm_core.py` | Shared `DmmWorker` / `nidmm.Session` logic |
| `dmm_web.py` | FastAPI REST API |
| `static/index.html` | Web UI |
| `requirements.txt` | Python dependencies |

## Security

The web server enables **CORS for all origins** and has **no authentication**. Use only on a **trusted LAN or VPN**, not exposed to the public internet.

## License

Specify your license here when you publish the repository.
