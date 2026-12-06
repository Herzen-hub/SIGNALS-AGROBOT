"""Probe local DobotLink WebSocket availability or serve a local VersePy ping test."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
from urllib.parse import urlparse


def probe_tcp(host: str, port: int, timeout_s: float = 3.0) -> tuple[bool, str]:
    """Check whether a TCP listener is reachable at host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, f"TCP connection succeeded to {host}:{port}"
    except OSError as exc:
        return False, f"TCP connection failed to {host}:{port} ({exc})"


def probe_dobotlink_ws(ws_url: str, timeout_s: float = 3.0) -> dict[str, object]:
    """Connect to DobotLink WebSocket and run read-only SearchDobot discovery calls."""
    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 9090

    reachable, tcp_msg = probe_tcp(host, port, timeout_s=timeout_s)
    if not reachable:
        return {
            "ws_url": ws_url,
            "tcp_reachable": False,
            "rpc_ok": False,
            "detail": tcp_msg,
        }

    try:
        from websockets.sync.client import connect
    except ImportError as exc:
        return {
            "ws_url": ws_url,
            "tcp_reachable": True,
            "rpc_ok": False,
            "detail": f"websockets package unavailable: {exc}",
        }

    methods = [
        "dobotlink.MagicianLite.SearchDobot",
        "dobotlink.MagicBox.SearchDobot",
        "dobotlink.Magician.SearchDobot",
    ]
    discoveries: dict[str, object] = {}
    try:
        with connect(ws_url, proxy=None, open_timeout=timeout_s, close_timeout=timeout_s) as ws:
            ws.socket.settimeout(timeout_s)
            for idx, method in enumerate(methods, start=1):
                payload = {
                    "jsonrpc": "2.0",
                    "id": idx,
                    "method": method,
                    "params": {},
                }
                ws.send(json.dumps(payload))
                raw = ws.recv()
                discoveries[method] = json.loads(raw) if isinstance(raw, str) else str(raw)
        return {
            "ws_url": ws_url,
            "tcp_reachable": True,
            "rpc_ok": True,
            "discoveries": discoveries,
        }
    except Exception as exc:
        return {
            "ws_url": ws_url,
            "tcp_reachable": True,
            "rpc_ok": False,
            "discoveries": discoveries,
            "detail": f"WebSocket/JSON-RPC probe failed: {exc}",
        }


def run_ping_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Serve GET /api/bridge/ping so DobotLab VersePy outbound HTTP can be tested."""

    class PingHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] == "/api/bridge/ping":
                body = json.dumps({"ok": True, "bridge": "agrobotics"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            print(f"[ping-server] {self.address_string()} - {format % args}")

    server = ThreadingHTTPServer((host, port), PingHandler)
    print(f"Serving GET http://{host}:{port}/api/bridge/ping (Ctrl+C to stop)...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped ping server.")
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe DobotLink or host a VersePy HTTP ping endpoint.")
    parser.add_argument(
        "--ping-server",
        action="store_true",
        help="Run lightweight HTTP server on 127.0.0.1:8000 for GET /api/bridge/ping",
    )
    parser.add_argument("--ws-url", default=os.getenv("DOBOTLINK_WS_URL", "ws://127.0.0.1:9090"))
    args = parser.parse_args()

    if args.ping_server:
        run_ping_server()
        return

    result = probe_dobotlink_ws(args.ws_url)
    print("=== DobotLab / DobotLink Bridge Probe ===")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
