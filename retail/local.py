"""Local Qwen profile. Deliberately sends no credentials to the loopback model."""

from .api import create_app
from .provider import Interpreter

app = create_app(
    model=Interpreter(
        "openai", "http://127.0.0.1:18183/v1/chat/completions", "local-qwen", timeout=120
    )
)
