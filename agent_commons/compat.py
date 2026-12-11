"""SDK stream adapter. All seats and seeds of a run share one request budget."""

import asyncio

FLAGS = {"strip-thinking", "strip-cache", "strip-parallel"}


class RequestLimit(Exception):
    pass


class Compat:
    def __init__(self, sdk, flags=(), max_requests=None):
        self.sdk = sdk
        self.flags = set(flags)
        unknown = self.flags - FLAGS
        if unknown:
            raise ValueError(f"unknown --compat option: {', '.join(sorted(unknown))}")
        if max_requests is not None and max_requests < 0:
            raise ValueError("--max-requests must be nonnegative")
        self.max_requests = max_requests
        self.requests = 0
        self.stopped = asyncio.Event()
        self.messages = self

    def stream(self, **request):
        if self.max_requests is not None and self.requests >= self.max_requests:
            self.stopped.set()
            raise RequestLimit(f"stopped at --max-requests {self.max_requests}")
        self.requests += 1

        def strip(body):
            body = dict(body)
            if "strip-thinking" in self.flags:
                body.pop("thinking", None)
            if "strip-cache" in self.flags:
                body.pop("cache_control", None)
            if "strip-parallel" in self.flags and isinstance(
                body.get("tool_choice"), dict
            ):
                choice = dict(body["tool_choice"])
                choice.pop("disable_parallel_tool_use", None)
                body["tool_choice"] = choice
            return body

        request = strip(request)
        if request.get("extra_body"):
            request["extra_body"] = strip(request["extra_body"])
        return self.sdk.messages.stream(**request)
