"""Real Ollama or OpenAI-compatible inference; never silently substitutes fixtures."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["search", "read_source", "read_history", "finish", "clarify"]},
        "reason": {"type": "string"},
        "query": {"type": "string"},
        "source_id": {"type": "string"},
        "summary": {"type": "string"},
        "question": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "object", "properties": {
            "claim": {"type": "string"}, "source_id": {"type": "string"}, "quote": {"type": "string"},
            "excerpt_id": {"type": "string"},
            "excerpt_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3}},
            "required": ["claim", "source_id", "excerpt_ids"], "additionalProperties": False}},
    },
    "required": ["action", "reason"], "additionalProperties": False,
}


class ModelError(RuntimeError):
    pass


class Model:
    def __init__(self):
        self.provider = os.environ.get("LABOPS_PROVIDER", "ollama")
        if self.provider not in ("ollama", "openai-compatible"):
            raise ValueError("LABOPS_PROVIDER must be ollama or openai-compatible")
        self.name = os.environ.get("LABOPS_MODEL", "gemma4:e2b-it-q4_K_M")
        self.base = os.environ.get("LABOPS_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
        parsed = urllib.parse.urlsplit(self.base)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Model endpoint must not contain credentials, query or fragment")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "host.docker.internal")):
            raise ValueError("Model endpoint requires HTTPS unless it is a local host")
        self.key = os.environ.get("LABOPS_API_KEY", "")
        # Local llama.cpp accepts schema-constrained response_format. Other
        # compatible endpoints vary, so require an explicit opt-in there.
        default_output = "schema" if parsed.hostname in ("localhost", "127.0.0.1") else "off"
        self.structured_output = os.environ.get("LABOPS_STRUCTURED_OUTPUT", default_output)
        if self.structured_output not in ("schema", "json", "off"):
            raise ValueError("LABOPS_STRUCTURED_OUTPUT must be schema, json or off")

    def describe(self):
        return {"provider": self.provider, "model": self.name, "endpoint": self.base,
                "mode": "live-model", "api_key_configured": bool(self.key),
                "structured_output": "schema" if self.provider == "ollama" else self.structured_output}

    def decide(self, messages):
        started = time.perf_counter()
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        if self.provider == "ollama":
            url = self.base + "/api/chat"
            body = {"model": self.name, "messages": messages, "stream": False, "think": False,
                    "format": DECISION_SCHEMA, "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1100}}
            if "LABOPS_NUM_GPU" in os.environ:
                body["options"]["num_gpu"] = int(os.environ["LABOPS_NUM_GPU"])
        else:
            url = self.base + "/chat/completions"
            body = {"model": self.name, "messages": messages, "stream": False, "temperature": 0,
                    "max_tokens": 1100}
            if self.structured_output == "schema":
                body["response_format"] = {"type": "json_schema", "json_schema": {
                    "name": "labops_decision", "strict": False, "schema": DECISION_SCHEMA}}
            elif self.structured_output == "json":
                body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        try:
            # Prevent cross-host redirects from forwarding credentials.
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            with urllib.request.build_opener(NoRedirect).open(request, timeout=180) as response:
                raw = json.load(response)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            # Provider error bodies may contain secrets; retain only safe error classification.
            raise ModelError(f"Model request failed ({type(error).__name__}). Check endpoint and local model service.") from None
        if self.provider == "ollama":
            content = raw.get("message", {}).get("content", "")
            usage = {"input_tokens": raw.get("prompt_eval_count"), "output_tokens": raw.get("eval_count")}
        else:
            content = raw.get("choices", [{}])[0].get("message", {}).get("content", "")
            usage = {"input_tokens": raw.get("usage", {}).get("prompt_tokens"),
                     "output_tokens": raw.get("usage", {}).get("completion_tokens")}
        usage.update(model=self.name, provider=self.provider, latency_seconds=round(time.perf_counter() - started, 3))
        try:
            value = json.loads(content.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
            if not isinstance(value, dict):
                raise ValueError()
        except (json.JSONDecodeError, ValueError, AttributeError):
            return {"action": "invalid", "reason": "Model returned malformed JSON", "raw_response": str(content)[:8000]}, usage
        return value, usage
