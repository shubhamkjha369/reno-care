"""Real HL7 v2 MLLP (Minimal Lower Layer Protocol) TCP server and client."""

from __future__ import annotations

import socket
import socketserver
import threading
from datetime import datetime, timezone
from typing import Any

from integrations.hl7_parser import build_hl7_ack, parse_hl7_message

MLLP_START = b"\x0b"
MLLP_END = b"\x1c\x0d"

_SERVER_LOCK = threading.Lock()
_MLLP_SERVER: socketserver.ThreadingTCPServer | None = None
_MLLP_THREAD: threading.Thread | None = None
_MLLP_ENDPOINT: tuple[str, int] | None = None
_MLLP_EVENTS: list[dict[str, Any]] = []


class _HL7MLLPHandler(socketserver.BaseRequestHandler):
    """Receive MLLP-framed HL7 v2 payload, parse it, and reply with MLLP-framed ACK."""

    def handle(self) -> None:
        self.request.settimeout(5.0)
        buf = bytearray()
        while len(buf) < 512 * 1024:
            chunk = self.request.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            if MLLP_END in buf:
                break

        raw_bytes = bytes(buf)
        if MLLP_START in raw_bytes and MLLP_END in raw_bytes:
            start_idx = raw_bytes.index(MLLP_START) + 1
            end_idx = raw_bytes.index(MLLP_END, start_idx)
            msg_str = raw_bytes[start_idx:end_idx].decode("utf-8", errors="replace")
        else:
            msg_str = raw_bytes.decode("utf-8", errors="replace")

        try:
            parsed = parse_hl7_message(msg_str)
            ack_code = "AA" if parsed.valid else "AE"
            ack_str = build_hl7_ack(parsed, ack_code)
            _MLLP_EVENTS.insert(
                0,
                {
                    "received_utc": datetime.now(timezone.utc).isoformat(),
                    "peer": str(self.client_address),
                    "message_type": parsed.message_type,
                    "control_id": parsed.message_control_id,
                    "uhid": parsed.patient_uhid,
                    "valid": parsed.valid,
                    "obs_count": len(parsed.observations),
                },
            )
            del _MLLP_EVENTS[25:]
        except Exception as exc:
            ack_str = f"MSH|^~\\&|RENALCARE|MLLP||||{datetime.now().strftime('%Y%m%d%H%M%S')}||ACK|ERR|P|2.5\nMSA|AE|ERR|{exc}"

        framed_ack = MLLP_START + ack_str.replace("\n", "\r").encode("utf-8") + MLLP_END
        self.request.sendall(framed_ack)


class _ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_mllp_gateway(host: str = "127.0.0.1", port: int = 2575) -> tuple[str, int]:
    """Start in-process HL7 v2 MLLP TCP server bound safely to localhost unless overridden."""
    global _MLLP_SERVER, _MLLP_THREAD, _MLLP_ENDPOINT
    with _SERVER_LOCK:
        if _MLLP_SERVER is not None and _MLLP_ENDPOINT is not None:
            return _MLLP_ENDPOINT
        server = _ReusableThreadingTCPServer((host, int(port)), _HL7MLLPHandler)
        actual_host, actual_port = server.server_address[:2]
        thread = threading.Thread(target=server.serve_forever, name="hl7-mllp-gateway", daemon=True)
        thread.start()
        _MLLP_SERVER = server
        _MLLP_THREAD = thread
        _MLLP_ENDPOINT = (str(actual_host), int(actual_port))
        return _MLLP_ENDPOINT


def stop_mllp_gateway() -> None:
    global _MLLP_SERVER, _MLLP_THREAD, _MLLP_ENDPOINT
    with _SERVER_LOCK:
        if _MLLP_SERVER is not None:
            _MLLP_SERVER.shutdown()
            _MLLP_SERVER.server_close()
        _MLLP_SERVER = None
        _MLLP_THREAD = None
        _MLLP_ENDPOINT = None


def get_mllp_status() -> dict[str, Any]:
    with _SERVER_LOCK:
        active = _MLLP_SERVER is not None and _MLLP_ENDPOINT is not None
        return {
            "active": active,
            "endpoint": f"{_MLLP_ENDPOINT[0]}:{_MLLP_ENDPOINT[1]}" if _MLLP_ENDPOINT else None,
            "recent_messages": list(_MLLP_EVENTS),
        }


def send_hl7_over_mllp(host: str, port: int, hl7_message: str, timeout: float = 4.0) -> str:
    """Send an MLLP-framed HL7 v2.x message to a TCP endpoint and return decoded ACK."""
    payload = MLLP_START + hl7_message.replace("\r\n", "\r").replace("\n", "\r").encode("utf-8") + MLLP_END
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(payload)
        chunks = bytearray()
        while len(chunks) < 64 * 1024:
            part = sock.recv(4096)
            if not part:
                break
            chunks.extend(part)
            if MLLP_END in chunks:
                break

    raw = bytes(chunks)
    if MLLP_START in raw and MLLP_END in raw:
        s = raw.index(MLLP_START) + 1
        e = raw.index(MLLP_END, s)
        return raw[s:e].decode("utf-8", errors="replace").replace("\r", "\n")
    return raw.decode("utf-8", errors="replace").replace("\r", "\n")
