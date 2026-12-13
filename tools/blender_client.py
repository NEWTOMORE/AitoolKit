"""Unified dual-protocol TCP client for Blender 5.2 MCP servers on localhost:9876."""

from __future__ import annotations

import json
import socket
import threading
from typing import Any

BLENDER_HOST = "127.0.0.1"
BLENDER_PORT = 9876

_PROTO_LOCK = threading.Lock()
_DETECTED_PROTOCOL: str | None = None      # 'ahujasid' | 'blender_org' | None
_DETECTED_ENDPOINT: tuple[str, int] | None = None

_PROTOCOL_LABELS = {
    "ahujasid": "MCP for Blender",
    "blender_org": "Blender Official MCP",
}


def reset_protocol_cache() -> None:
    """Clear the cached Blender MCP protocol detection state."""
    global _DETECTED_PROTOCOL, _DETECTED_ENDPOINT
    with _PROTO_LOCK:
        _DETECTED_PROTOCOL = None
        _DETECTED_ENDPOINT = None


def _recv_json_raw(sock: socket.socket, timeout: float) -> dict[str, Any] | None:
    """Read incrementally from a persistent raw-JSON socket (ahujasid MCP for Blender) until a JSON object parses."""
    sock.settimeout(timeout)
    chunks: list[bytes] = []
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            break
        chunks.append(chunk)
        try:
            raw = b"".join(chunks).decode("utf-8")
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {"status": "success", "result": obj}
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    if chunks:
        try:
            obj = json.loads(b"".join(chunks).decode("utf-8", errors="replace").strip())
            return obj if isinstance(obj, dict) else {"status": "success", "result": obj}
        except Exception:
            return None
    return None


def _recv_json_null(sock: socket.socket, timeout: float) -> dict[str, Any] | None:
    """Read until null terminator from a blender_org MCP socket."""
    sock.settimeout(timeout)
    buf = b""
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            break
        buf += chunk
        if b"\0" in buf:
            buf = buf.split(b"\0", 1)[0]
            break
    raw_str = buf.rstrip(b"\0").decode("utf-8", errors="replace").strip()
    if not raw_str:
        return None
    obj = json.loads(raw_str)
    return obj if isinstance(obj, dict) else {"status": "success", "result": obj}


def _normalize_resp(resp: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(resp, dict):
        return None
    if resp.get("status") == "ok":
        resp["status"] = "success"
    return resp


def _build_ahujasid_request(cmd_type: str, params: dict | None = None) -> dict[str, Any]:
    p = dict(params or {})
    if cmd_type == "ping":
        return {"type": "ping", "params": {}}
    if cmd_type == "get_scene_info":
        return {"type": "get_scene_info", "params": {}}
    if cmd_type == "execute_code":
        return {"type": "execute_code", "params": {"code": str(p.get("code") or "")}}
    if cmd_type == "get_viewport_screenshot":
        return {"type": "get_viewport_screenshot", "params": p}
    return {"type": cmd_type, "params": p}


def _build_blender_org_request(cmd_type: str, params: dict | None = None) -> dict[str, Any]:
    p = dict(params or {})
    if cmd_type == "ping":
        return {"type": "execute", "code": "result = {'pong': True}", "strict_json": True}
    if cmd_type == "get_scene_info":
        return {
            "type": "execute",
            "code": "import bpy\nresult = {'objects': [{'name': o.name, 'type': o.type} for o in bpy.data.objects]}",
            "strict_json": True,
        }
    if cmd_type == "execute_code":
        code = str(p.get("code", ""))
        wrapped_code = (
            f"{code}\n"
            "if not isinstance(globals().get('result'), dict):\n"
            "    result = {'value': repr(globals().get('result'))}\n"
        )
        return {"type": "execute", "code": wrapped_code, "strict_json": False}
    return {"type": cmd_type, **p}


def detect_blender_protocol(
    host: str | None = None,
    port: int | None = None,
    timeout: float = 1.5,
) -> str | None:
    """Detect whether localhost:9876 runs ahujasid 'MCP for Blender' or official 'blender_org' MCP."""
    global _DETECTED_PROTOCOL, _DETECTED_ENDPOINT
    h = host or BLENDER_HOST
    p = BLENDER_PORT if port is None else int(port)

    # Probe 1: ahujasid MCP for Blender (raw JSON without null byte)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(min(1.0, float(timeout)))
    try:
        sock.connect((h, p))
        sock.sendall(b'{"type": "ping"}')
        resp = _normalize_resp(_recv_json_raw(sock, min(0.45, float(timeout))))
        if resp and resp.get("status") == "success":
            with _PROTO_LOCK:
                _DETECTED_PROTOCOL = "ahujasid"
                _DETECTED_ENDPOINT = (h, p)
            return "ahujasid"
    except Exception:
        pass
    finally:
        try:
            sock.close()
        except Exception:
            pass

    # Probe 2: lab_blender_org/mcp (null-byte terminated execute)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(min(1.0, float(timeout)))
    try:
        sock.connect((h, p))
        req = (json.dumps(_build_blender_org_request("ping")) + "\0").encode("utf-8")
        sock.sendall(req)
        resp = _normalize_resp(_recv_json_null(sock, float(timeout)))
        if resp and resp.get("status") == "success":
            with _PROTO_LOCK:
                _DETECTED_PROTOCOL = "blender_org"
                _DETECTED_ENDPOINT = (h, p)
            return "blender_org"
    except Exception:
        pass
    finally:
        try:
            sock.close()
        except Exception:
            pass

    reset_protocol_cache()
    return None


def _send_with_protocol(
    proto: str,
    cmd_type: str,
    params: dict | None,
    host: str,
    port: int,
    recv_timeout: float,
) -> dict[str, Any] | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    try:
        sock.connect((host, port))
        if proto == "ahujasid":
            payload = json.dumps(_build_ahujasid_request(cmd_type, params)).encode("utf-8")
            sock.sendall(payload)
            return _normalize_resp(_recv_json_raw(sock, recv_timeout))
        payload = (json.dumps(_build_blender_org_request(cmd_type, params)) + "\0").encode("utf-8")
        sock.sendall(payload)
        return _normalize_resp(_recv_json_null(sock, recv_timeout))
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def blender_send(
    cmd_type: str,
    params: dict | None = None,
    recv_timeout: float = 15.0,
    *,
    host: str | None = None,
    port: int | None = None,
) -> dict | None:
    """Send a JSON command to whichever Blender 5.2 MCP server is listening on localhost:9876."""
    h = host or BLENDER_HOST
    p = BLENDER_PORT if port is None else int(port)

    with _PROTO_LOCK:
        proto = _DETECTED_PROTOCOL if _DETECTED_ENDPOINT == (h, p) else None

    if proto is None:
        proto = detect_blender_protocol(h, p, timeout=min(2.0, float(recv_timeout)))
        if proto is None:
            return None

    resp = _send_with_protocol(proto, cmd_type, params, h, p, recv_timeout)
    if resp is not None:
        return resp

    # Retry once with fresh detection in case Blender swapped MCP addons on port 9876
    reset_protocol_cache()
    proto = detect_blender_protocol(h, p, timeout=min(2.0, float(recv_timeout)))
    if proto is None:
        return None
    return _send_with_protocol(proto, cmd_type, params, h, p, recv_timeout)


def get_blender_protocol(timeout: float = 1.5, *, host: str | None = None, port: int | None = None) -> str:
    """Return human-readable active Blender MCP protocol name if online, else ''."""
    proto = detect_blender_protocol(host=host, port=port, timeout=timeout)
    return _PROTOCOL_LABELS.get(proto or "", "")


def is_blender_connected(timeout: float = 1.5) -> bool:
    """Return True if Blender 5.2 MCP server is listening and responding to ping."""
    try:
        res = blender_send("ping", recv_timeout=timeout)
        return res is not None and res.get("status") == "success"
    except Exception:
        return False
