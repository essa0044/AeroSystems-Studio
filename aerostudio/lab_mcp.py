"""Local read-only MCP tools for Systems and Aerodynamics. All inputs are inline."""

import sys

from . import __version__, lab_api


PROTOCOL_VERSION = "2025-11-25"
TOOLS = [
    {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {**required, **optional},
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    }
    for name, (description, required, optional) in lab_api.OPERATIONS.items()
]


def _reply(identifier, result):
    return {"jsonrpc": "2.0", "id": identifier, "result": result}


def _error(identifier, code, message):
    return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}}


def _text_content(text):
    return [{"type": "text", "text": text}]


def _call_tool(identifier, params):
    name = params.get("name")
    if not isinstance(name, str) or name not in lab_api.OPERATIONS:
        return _error(identifier, -32602, "Unknown lab tool.")
    if "task" in params:
        return _error(identifier, -32602, "Tasks are unsupported.")
    try:
        payload = lab_api.invoke(name, params.get("arguments", {}))
        text = lab_api.json_text(payload)
    except ValueError as exc:
        return _reply(identifier, {"isError": True, "content": _text_content(str(exc)[:1000])})
    return _reply(
        identifier,
        {
            "isError": False,
            "content": _text_content(text),
            "structuredContent": payload,
        },
    )


class Session:
    def __init__(self):
        self.initialized = False
        self.ready = False

    def handle(self, request):
        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
        ):
            return _error(None, -32600, "Invalid JSON-RPC request.")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if (
                self.initialized
                and method == "notifications/initialized"
                and isinstance(params, dict)
            ):
                self.ready = True
            return None
        identifier = request["id"]
        if type(identifier) not in (str, int):
            return _error(None, -32600, "Invalid request ID.")
        if not isinstance(params, dict):
            return _error(identifier, -32602, "Expected named parameters.")
        if method == "ping":
            return _reply(identifier, {})
        if method == "initialize":
            return self._initialize(identifier, params)
        if method not in ("tools/list", "tools/call"):
            return _error(identifier, -32601, "Method not found.")
        if not self.ready:
            return _error(identifier, -32002, "Initialize this session before calling tools.")
        if method == "tools/list":
            if "cursor" in params:
                return _error(identifier, -32602, "Unknown tools cursor.")
            return _reply(identifier, {"tools": TOOLS})
        return _call_tool(identifier, params)

    def _initialize(self, identifier, params):
        if self.initialized:
            return _error(identifier, -32600, "Session is already initialized.")
        info = params.get("clientInfo")
        if (
            not isinstance(params.get("protocolVersion"), str)
            or not isinstance(params.get("capabilities"), dict)
            or not isinstance(info, dict)
            or not all(isinstance(info.get(key), str) for key in ("name", "version"))
        ):
            return _error(
                identifier, -32602, "Expected protocolVersion, capabilities and clientInfo."
            )
        self.initialized = True
        return _reply(
            identifier,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "aerosystems-studio-systems-lab", "version": __version__},
            },
        )


def serve(source, destination):
    session = Session()
    limit = lab_api.MAX_REQUEST_BYTES
    while raw := source.readline(limit + 2):
        try:
            if len(raw) > limit and not raw.endswith(b"\n"):  # a short last line may lack one
                while raw and not raw.endswith(b"\n"):
                    raw = source.readline(limit + 2)
                raise ValueError(f"Expected a newline-delimited message of at most {limit} bytes.")
            request = lab_api.parse_json(raw.removesuffix(b"\n").removesuffix(b"\r"))
        except ValueError as exc:
            response = _error(None, -32700, str(exc))
        else:
            response = session.handle(request)
        if response is not None:
            destination.write(lab_api.json_text(response).encode("ascii") + b"\n")
            destination.flush()


def main() -> None:
    serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
