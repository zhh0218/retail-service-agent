"""Closed pilot profile: offline or one named service on the private Compose network."""

import os
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from .planner_model import DecisionModel
from .provider import Interpreter

URL = "http://llama:8080/v1/chat/completions"
MODEL = "local-qwen"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise OSError("Pilot model redirects are disabled")


def internal(request, timeout):
    if request.full_url != URL or request.has_header("Authorization"):
        raise OSError("Invalid pilot destination")
    return build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout)


def providers():
    policy = os.environ.get("RETAIL_PILOT_MODEL", "offline")
    if policy == "offline":
        return None, None
    if policy != "llama":
        raise RuntimeError("RETAIL_PILOT_MODEL must be offline or llama")
    return (
        Interpreter("openai", URL, MODEL, timeout=20, requester=internal),
        DecisionModel(URL, MODEL, requester=internal),
    )
