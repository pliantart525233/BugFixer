# Functions for sending requests to the local Ollama model

"""Local Ollama JSON inference, with optional model-provided thinking audit."""
# Imports
import json
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class OllamaError(RuntimeError):
    pass


class LocalModel:
    def __init__(self, model: str, endpoint: str = "http://127.0.0.1:11434/api/chat",
                 context: int = 8192, trace=None, thinking: bool = True):
        self.model = model
        self.endpoint = endpoint
        self.context = context
        self.trace = trace
        self.thinking = thinking

    def ask(self, system: str, payload: dict) -> dict:
        # In this starter, every agent's system prompt begins with its explicit role.
        agent = next((role for role in (
            "ManagerAgent",
            "ReproductionAgent",
            "DiagnosisAgent",
            "RepairAgent",
        )
                      if f"You are {role}" in system), "Model")
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, separators=(",", ":"), ensure_ascii=False)},
            ],
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0,
                "num_ctx": self.context,
                "num_predict": min(4096, self.context // 2),
            },
        }
        body["think"] = self.thinking
        if self.trace:
            self.trace.log(agent, "model.request", "Prompt sent to the local model", details={
                "model": self.model, "context": self.context,
                "system_prompt": system, "user_payload": payload,
                "thinking_requested": self.thinking,
                "note": "This is the complete application-level prompt, not hidden model state.",
            })
        started = time.perf_counter()
        request = Request(
            self.endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=300) as response:
                result = json.load(response)
        except (HTTPError, URLError, TimeoutError) as exc:
            if self.trace:
                self.trace.log(agent, "model.error", "Ollama request failed", details={
                    "error": str(exc), "elapsed_seconds": round(time.perf_counter() - started, 2)
                }, status="ERROR")
            raise OllamaError(f"Cannot call Ollama at {self.endpoint}: {exc}") from exc
        try:
            message = result["message"]["content"]
            parsed = json.loads(message)
            if not isinstance(parsed, dict):
                raise ValueError("the model returned a JSON value, not an object")
        except (KeyError, ValueError, TypeError) as exc:
            if self.trace:
                self.trace.log(agent, "model.error", "Model produced an invalid JSON response", details={
                    "raw_content": result.get("message", {}).get("content"),
                    "model_thinking": result.get("message", {}).get("thinking"),
                    "error": str(exc),
                }, status="ERROR")
            raise OllamaError(f"Model did not return a valid JSON object: {exc}") from exc
        if self.trace:
            thought = result.get("message", {}).get("thinking")
            self.trace.log(agent, "model.response", "Model returned its findings", details={
                "parsed_response": parsed,
                "raw_content": message,
                "model_thinking": thought or None,
                "thinking_available": bool(thought),
                "thinking_note": ("This is the reasoning text returned by Ollama, not a verified "
                                  "account of all internal computation."),
                "timing": {
                    "wall_seconds": round(time.perf_counter() - started, 2),
                    "ollama_total_seconds": round(result.get("total_duration", 0) / 1e9, 2),
                    "prompt_tokens": result.get("prompt_eval_count"),
                    "output_tokens": result.get("eval_count"),
                },
            }, status="DONE")
        return parsed
