"""Exercise actual VeADK + LiteLLM against a loopback HTTP server, without a cloud account."""

import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch


class LocalModel(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, payload))
        first = len(self.server.calls) == 1
        msg = {"role": "assistant", "content": "OK"}
        if first:
            msg.update(
                content=None,
                tool_calls=[
                    {
                        "type": "function",
                        "id": "call_one",
                        "function": {
                            "name": "propose_preferences",
                            "arguments": json.dumps({"min_cpu": 7}),
                        },
                    }
                ],
            )
        data = {
            "id": "chatcmpl-local",
            "object": "chat.completion",
            "created": 1770000000,
            "model": "test-model",
            "choices": [
                {"index": 0, "message": msg, "finish_reason": "tool_calls" if first else "stop"}
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


connect = socket.socket.connect


def local_only(sock, addr):
    if isinstance(addr, tuple) and addr[0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("Network access outside loopback blocked in this smoke test")
    return connect(sock, addr)


def main():
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalModel) as model:
        model.calls = []
        os.environ.update(
            MODEL_AGENT_NAME="test-model",
            MODEL_AGENT_API_KEY="local-placeholder",
            MODEL_AGENT_API_BASE=f"http://127.0.0.1:{model.server_port}/v1",
            LITELLM_LOCAL_MODEL_COST_MAP="True",
            NO_PROXY="127.0.0.1,localhost",
            OTEL_SDK_DISABLED="true",
        )
        worker = Thread(target=model.serve_forever, daemon=True)
        worker.start()
        try:
            with patch.object(socket.socket, "connect", local_only):
                from fastapi.testclient import TestClient
                from integrations.veadk_service import app

                with TestClient(app) as client:
                    response = client.post(
                        "/interpret", json={"text": "笔记本换最便宜的 i7 或更高"}
                    )
                    result = response.json()
                    print("VeADK result", response.status_code, result)
                    assert result["edit"]["min_cpu"] == 7
                    assert (
                        result["usage"]["tool_calls"] == 1 and result["usage"]["model_calls"] == 2
                    )
                    assert len(model.calls) == 2 and model.calls[0][0] == "/v1/chat/completions"
                    assert (
                        model.calls[0][1]["tools"][0]["function"]["name"] == "propose_preferences"
                    )
                    assert model.calls[1][1]["messages"][-1]["role"] == "tool"
        finally:
            model.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
