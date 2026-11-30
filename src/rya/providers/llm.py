"""LLM provider seam for ``ctx.llm`` — real multi-provider, mock fallback.

Pattern borrowed from openclaw's `createLlm` factory: the manifest declares
``model.provider`` (auto | mock | anthropic | openai) and a model name; the
factory returns the matching provider. Real providers are called over plain HTTP
(stdlib ``urllib``, no SDK dependency), so the real path works on a base install.

- ``auto`` (default): real if an API key is present, else mock — zero-config dev.
- ``mock``: deterministic offline stub (keeps tests + CI reproducible).
- ``anthropic`` / ``openai``: require the matching API key; error clearly if missing.

The call is journaled by the runtime, so replays after an approval pause never
re-bill the model.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Optional

from ..errors import RyaError

# Names that mean "no real model chosen yet" — fall back to an env/default model.
_PLACEHOLDER_NAMES = {"mock-llm", "mock-llm-mini", "mock", "dev"}
_DEFAULT_ANTHROPIC = "claude-haiku-4-5-20251001"
_DEFAULT_OPENAI = "gpt-4.1-mini"


def resolve_provider(provider: str = "auto") -> str:
    """Resolve ``auto`` to a concrete provider based on which API key is present.

    Keyless mode (``RYA_KEYLESS=1``) forces the Governance Adapter: it refuses
    ``anthropic``/``openai`` even if a key is present, so a leaked credential is
    never used. ``mock`` stays available for offline dev/tests (it holds no key),
    and an explicit ``adapter`` always routes to the keyless path."""
    if os.environ.get("RYA_KEYLESS") == "1":
        from . import adapter as _adapter
        _adapter.assert_keyless()
        if provider in ("auto", "anthropic", "openai"):
            return "adapter"
    if os.environ.get("RYA_FORCE_MOCK") == "1":
        return "mock"  # CI / offline evals, regardless of manifest provider
    if provider and provider != "auto":
        return provider
    if os.environ.get("RYA_BEDROCK") == "1":
        return "bedrock"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return "mock"


# Back-compat: earlier code called active_provider() with no manifest context.
def active_provider() -> str:
    return resolve_provider("auto")


def _stringify(input: dict) -> str:
    return json.dumps(input, default=str)


def _http_json(url: str, headers: dict, payload: dict, timeout: int = 60) -> dict:
    from ..guard import check_egress
    check_egress(url, "POST")  # Action Guard egress check
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise RyaError("E_RUNTIME", f"LLM provider HTTP {e.code}: {body}",
                       hint="Check the API key, model name, and quota.")
    except urllib.error.URLError as e:
        raise RyaError("E_RUNTIME", f"LLM request failed: {e.reason}",
                       hint="Check network egress to the provider.")


def _mock_text(system: str, input: dict) -> str:
    cust = input.get("customer") if isinstance(input, dict) else None
    name = cust.get("name") if isinstance(cust, dict) else "customer"
    return f"[mock-llm] {system.strip()} -> draft for {name}"


def _mock_structured(schema: dict) -> dict:
    """A deterministic object that satisfies a JSON schema's required fields —
    keeps structured-output tests reproducible offline."""
    props = (schema or {}).get("properties", {})
    required = (schema or {}).get("required", list(props.keys()))
    out = {}
    for key in required:
        spec = props.get(key, {})
        t = spec.get("type", "string")
        if "enum" in spec and spec["enum"]:
            out[key] = spec["enum"][0]
        elif t in ("number", "integer"):
            out[key] = 0
        elif t == "boolean":
            out[key] = False
        elif t == "array":
            out[key] = []
        elif t == "object":
            out[key] = {}
        else:
            out[key] = f"mock-{key}"
    return out


def _validate(obj, schema: dict) -> None:
    """Lightweight structural check (required keys + top-level types). Avoids a
    hard jsonschema dependency; raises RyaError on mismatch."""
    if not isinstance(obj, dict):
        raise RyaError("E_LLM_SCHEMA", "structured output is not a JSON object.")
    for key in (schema or {}).get("required", []):
        if key not in obj:
            raise RyaError("E_LLM_SCHEMA", f"structured output missing required field '{key}'.")


def _repair_json(s: str) -> dict:
    """Mechanical salvage of near-JSON a model emitted. Three deterministic
    fixes, applied in order, each cheap and value-preserving:
    1. strip trailing commas before } or ],
    2. truncated output: walk the string with a mini state machine and close
       whatever strings/brackets are still open at the end,
    3. if the tail is mid-value after truncation, cut back to the last COMPLETE
       value (the last , or { or [ at depth) and then close brackets.
    Raises the original JSONDecodeError shape (json.loads) when unsalvageable."""
    s = re.sub(r",\s*([}\]])", r"\1", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    # State machine: find where the last parseable prefix ends.
    stack, in_str, esc, last_safe = [], False, False, 0
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            if not stack:
                last_safe = i + 1
        elif ch == ",":
            last_safe = i
    if in_str:
        s += '"'
        in_str = False
    # A tail that ends mid-number (or mid-true/false/null) must NOT be closed
    # around: "3" may have been 30000 and a silently wrong figure is worse
    # than a dropped one. Strip the partial token back to the last delimiter.
    m = re.search(r'[,\[\{:]\s*(-?\d[\d.eE+-]*|t(r(u)?)?|f(a(l(s)?)?)?|n(u(l)?)?)\s*$', s)
    if m:
        s = s[:m.start() + 1]
        s = re.sub(r"[,:]\s*$", "", s)
        # a dict whose last pair lost its value also lost its key
        s = re.sub(r',?\s*"[^"]*"\s*$', "", s)
    closers = "".join(reversed(stack))
    for candidate in (s + closers,):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    # Cut back to the last complete value, drop the partial tail, close up.
    cut = s
    for _ in range(50):
        j = max(cut.rfind(","), 0)
        if j <= 0:
            break
        cut = cut[:j]
        # Recompute open brackets for the shortened prefix.
        st, ins, e2 = [], False, False
        for ch in cut:
            if ins:
                if e2:
                    e2 = False
                elif ch == "\\":
                    e2 = True
                elif ch == '"':
                    ins = False
                continue
            if ch == '"':
                ins = True
            elif ch in "{[":
                st.append("}" if ch == "{" else "]")
            elif ch in "}]" and st:
                st.pop()
        try:
            return json.loads((cut + '"' if ins else cut) + "".join(reversed(st)))
        except json.JSONDecodeError:
            continue
    return json.loads(s)  # raise with the original diagnostics


def _extract_json(text: str) -> dict:
    """Pull a JSON object out of a model response (handles ```json fences).
    Falls back to a mechanical repair pass for near-JSON (trailing commas,
    output truncated mid-value by the token cap) - those were the dominant
    cause of deterministic extraction failures on huge workbook chunks."""
    s = text.strip()
    if "```" in s:
        s = s.split("```", 2)[1]
        if s.startswith("json"):
            s = s[4:]
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        s = s[start:end + 1]
    elif start >= 0:
        s = s[start:]  # no closing brace at all - truncated output; let repair close it
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return _repair_json(s)


def _anthropic(name, system, content, temperature, max_tokens) -> dict:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "model.provider is 'anthropic' but ANTHROPIC_API_KEY is not set.",
                       hint="Set ANTHROPIC_API_KEY, or use model.provider: mock for offline dev.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_LLM_MODEL", _DEFAULT_ANTHROPIC)
    payload = {"model": model, "max_tokens": max_tokens or 1024, "system": system,
               "messages": [{"role": "user", "content": content}]}
    if temperature is not None:
        payload["temperature"] = temperature
    j = _http_json("https://api.anthropic.com/v1/messages",
                   {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                   payload)
    text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
    u = j.get("usage") or {}
    return {"text": text, "model": model, "provider": "anthropic",
            "usage": {"input": u.get("input_tokens"), "output": u.get("output_tokens")} if u else None}


def _openai(name, system, content, temperature, max_tokens) -> dict:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "model.provider is 'openai' but OPENAI_API_KEY is not set.",
                       hint="Set OPENAI_API_KEY, or use model.provider: mock for offline dev.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_OPENAI_MODEL", _DEFAULT_OPENAI)
    payload = {"model": model, "messages": [{"role": "system", "content": system},
                                            {"role": "user", "content": content}]}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = max_tokens
    j = _http_json("https://api.openai.com/v1/chat/completions",
                   {"Authorization": f"Bearer {key}", "content-type": "application/json"}, payload)
    text = j["choices"][0]["message"]["content"]
    u = j.get("usage") or {}
    return {"text": text, "model": model, "provider": "openai",
            "usage": {"input": u.get("prompt_tokens"), "output": u.get("completion_tokens")} if u else None}


# ---- token streaming --------------------------------------------------------
def _sse_events(resp):
    """Yield parsed JSON payloads from an SSE byte stream (``data: {...}`` lines)."""
    for raw in resp:
        line = raw.decode(errors="replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


def _http_stream(url: str, headers: dict, payload: dict, timeout: int = 120):
    from ..guard import check_egress
    check_egress(url, "POST")
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise RyaError("E_RUNTIME", f"LLM provider HTTP {e.code}: {body}",
                       hint="Check the API key, model name, and quota.")
    except urllib.error.URLError as e:
        raise RyaError("E_RUNTIME", f"LLM request failed: {e.reason}",
                       hint="Check network egress to the provider.")


def _anthropic_stream(name, system, content, temperature, max_tokens, on_token) -> dict:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "model.provider is 'anthropic' but ANTHROPIC_API_KEY is not set.",
                       hint="Set ANTHROPIC_API_KEY, or use model.provider: mock for offline dev.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_LLM_MODEL", _DEFAULT_ANTHROPIC)
    payload = {"model": model, "max_tokens": max_tokens or 1024, "system": system,
               "messages": [{"role": "user", "content": content}], "stream": True}
    if temperature is not None:
        payload["temperature"] = temperature
    resp = _http_stream("https://api.anthropic.com/v1/messages",
                        {"x-api-key": key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json", "accept": "text/event-stream"}, payload)
    parts, usage_in, usage_out = [], None, None
    with resp:
        for ev in _sse_events(resp):
            t = ev.get("type")
            if t == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                chunk = ev["delta"].get("text", "")
                if chunk:
                    parts.append(chunk)
                    on_token(chunk)
            elif t == "message_start":
                usage_in = (ev.get("message", {}).get("usage") or {}).get("input_tokens")
            elif t == "message_delta":
                usage_out = (ev.get("usage") or {}).get("output_tokens")
    return {"text": "".join(parts), "model": model, "provider": "anthropic",
            "usage": {"input": usage_in, "output": usage_out} if usage_in or usage_out else None}


def _openai_stream(name, system, content, temperature, max_tokens, on_token) -> dict:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "model.provider is 'openai' but OPENAI_API_KEY is not set.",
                       hint="Set OPENAI_API_KEY, or use model.provider: mock for offline dev.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_OPENAI_MODEL", _DEFAULT_OPENAI)
    payload = {"model": model, "stream": True, "stream_options": {"include_usage": True},
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": content}]}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = max_tokens
    resp = _http_stream("https://api.openai.com/v1/chat/completions",
                        {"Authorization": f"Bearer {key}", "content-type": "application/json",
                         "accept": "text/event-stream"}, payload)
    parts, usage = [], None
    with resp:
        for ev in _sse_events(resp):
            choices = ev.get("choices") or []
            if choices:
                chunk = (choices[0].get("delta") or {}).get("content") or ""
                if chunk:
                    parts.append(chunk)
                    on_token(chunk)
            if ev.get("usage"):
                usage = {"input": ev["usage"].get("prompt_tokens"),
                         "output": ev["usage"].get("completion_tokens")}
    return {"text": "".join(parts), "model": model, "provider": "openai", "usage": usage}


def _mock_stream(system: str, input: dict, on_token) -> str:
    text = _mock_text(system, input)
    for i, word in enumerate(text.split(" ")):
        on_token(word if i == 0 else " " + word)
    return text


def respond(*, system: str, input: dict, model_default: str = "mock-llm", provider: str = "auto",
            temperature: Optional[float] = None, max_tokens: Optional[int] = None,
            schema: Optional[dict] = None, on_token=None, documents: Optional[list] = None) -> dict:
    """Return ``{text, model, provider, usage[, json]}``. Mock path never raises.

    When ``schema`` (a JSON Schema) is given, the model is asked for JSON and the
    result is parsed + validated into ``json`` — first-class structured output.
    When ``on_token`` is given, the response is generated via the provider's
    streaming API and each text chunk is delivered to the callback as it
    arrives; the returned dict is identical to the non-streaming shape."""
    effective = resolve_provider(provider)
    sys = system
    # Bedrock (non-streaming) returns structured output through a forced tool, so
    # the "respond with only JSON" instruction is for the text-parsing providers.
    tool_json = effective == "bedrock" and not on_token and schema is not None
    if tool_json:
        sys = system + "\n\nReturn the result by calling the emit_result tool."
    elif schema is not None and effective != "mock":
        sys = (system + "\n\nRespond with ONLY a JSON object matching this JSON Schema "
               "(no prose, no code fences):\n" + json.dumps(schema))
    content = _stringify(input)
    if documents and effective not in ("bedrock", "mock"):
        raise RyaError("E_VALIDATION", f"documents are not supported on the '{effective}' provider yet.",
                       hint="Use model.provider: bedrock for document-grounded calls.")
    if effective == "bedrock":
        out = (_bedrock_stream(model_default, sys, content, temperature,
                               max_tokens or (1024 if schema else None), on_token, documents)
               if on_token else
               _bedrock(model_default, sys, content, temperature,
                        max_tokens or (1024 if schema else None), documents,
                        schema=schema if tool_json else None))
    elif effective == "anthropic":
        out = (_anthropic_stream(model_default, sys, content, temperature,
                                 max_tokens or (1024 if schema else None), on_token)
               if on_token else
               _anthropic(model_default, sys, content, temperature, max_tokens or (1024 if schema else None)))
    elif effective == "openai":
        out = (_openai_stream(model_default, sys, content, temperature, max_tokens, on_token)
               if on_token else
               _openai(model_default, sys, content, temperature, max_tokens))
    elif effective == "adapter":
        # Keyless path: no provider key, only the Platform Token; fails closed.
        from . import adapter as _adapter
        out = _adapter.adapter_respond(model_default, sys, content, temperature,
                                       max_tokens or (1024 if schema else None), on_token)
    else:
        text = _mock_stream(system, input, on_token) if on_token else _mock_text(system, input)
        out = {"text": text, "model": model_default, "provider": "mock", "usage": None}
        if schema is not None:
            out["json"] = _mock_structured(schema)
        return out
    if schema is not None:
        # A response cut off at max_tokens is half a JSON object; parsing it fails
        # with "Expecting property name ..." and the real cause is invisible. Say so.
        if out.get("stopReason") == "max_tokens":
            raise RyaError("E_LLM_TRUNCATED",
                           f"structured output hit max_tokens ({max_tokens}) and was cut off "
                           f"after {len(out.get('text') or '')} characters.",
                           hint="Raise max_tokens on this model route, or split the input.")
        try:
            obj = out["json"] if isinstance(out.get("json"), dict) else _extract_json(out["text"])
        except json.JSONDecodeError as e:
            head = (out.get("text") or "").strip().replace("\n", " ")[:160]
            raise RyaError("E_LLM_SCHEMA",
                           f"structured output was not JSON ({e}); stopReason="
                           f"{out.get('stopReason')}; reply began: {head!r}") from e
        _validate(obj, schema)
        out["json"] = obj
    return out


# ---- AWS Bedrock (Converse API, IAM-signed via boto3) -----------------------
# No API key: auth is the ambient AWS identity (IAM role / profile), which is
# what banks and other keyless-by-policy environments require. The model name
# is a Bedrock inference profile id (e.g. ``us.anthropic.claude-haiku-4-5``).
_DEFAULT_BEDROCK = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


#: How long to wait for a Converse response. botocore's default read_timeout is 60
#: seconds, which is a sensible default for an API that answers quickly and a bad
#: one for token generation: a large prompt on a mid-size model routinely takes
#: longer than that, and the failure does not look like a timeout. botocore retries
#: first, so one slow call becomes several, and what surfaces is the job's own
#: deadline - a "Read timeout on endpoint URL" after ten minutes on a call that
#: needed three. Composing a 45-section credit report from a full document pack is
#: exactly that shape. Overridable because the right number depends on the model
#: and the prompt, not on the framework.
_BEDROCK_READ_TIMEOUT = int(os.environ.get("RYA_BEDROCK_READ_TIMEOUT", "300"))
_BEDROCK_MAX_ATTEMPTS = int(os.environ.get("RYA_BEDROCK_MAX_ATTEMPTS", "3"))
#: "adaptive" adds a client-side token-bucket rate limiter that slows this
#: process down when Bedrock starts throttling, instead of letting a hundred
#: concurrent jobs hammer the endpoint in lockstep and burn their retry
#: budgets on synchronized 429s. "standard" remains available for dev.
_BEDROCK_RETRY_MODE = os.environ.get("RYA_BEDROCK_RETRY_MODE", "adaptive")


def _bedrock_client():
    try:
        import boto3  # optional dep: pip install 'rya[bedrock]'
        from botocore.config import Config
    except ImportError:
        raise RyaError("E_VALIDATION", "model.provider is 'bedrock' but boto3 is not installed.",
                       hint="pip install 'rya[bedrock]' (or add boto3 to the project).")
    region = (os.environ.get("RYA_BEDROCK_REGION") or os.environ.get("AWS_REGION")
              or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1")
    # connect_timeout stays short: failing to reach the endpoint is a fast failure
    # and worth retrying immediately. Only the wait for generated tokens is long.
    return boto3.client("bedrock-runtime", region_name=region,
                        config=Config(connect_timeout=15,
                                      read_timeout=_BEDROCK_READ_TIMEOUT,
                                      retries={"max_attempts": _BEDROCK_MAX_ATTEMPTS,
                                               "mode": _BEDROCK_RETRY_MODE}))


def _bedrock_model(name):
    return name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_BEDROCK_MODEL", _DEFAULT_BEDROCK)


def _bedrock_error(e) -> RyaError:
    return RyaError("E_RUNTIME", f"Bedrock call failed: {e}",
                    hint="Check AWS credentials, RYA_BEDROCK_REGION, and Bedrock model access.")


#: Converse carries these as IMAGE blocks, which the model looks at, rather than
#: document blocks, which go through a server-side text parser. The distinction
#: matters for scanned paper: a photograph of a page carries no text, so a document
#: block comes back empty and the caller cannot tell that from a blank page.
IMAGE_FORMATS = ("png", "jpeg", "gif", "webp")


#: Bedrock rejects an image with either side over 8000 px ("At least one of the
#: image dimensions exceed max allowed size") and one over 3.75 MB. A tall scan or
#: a long screenshot crossed it and the file was never classified (UAT 9 Nov,
#: F N Equipment Rental 9791577: three attempts, three ValidationExceptions).
_MAX_IMAGE_SIDE = 7900
_MAX_IMAGE_BYTES = 3_750_000


def _fit_image(raw: bytes, fmt: str):
    """(bytes, format) shrunk to fit Bedrock's image limits; unchanged when it
    already fits or when Pillow is not available to measure it."""
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
    except Exception:
        return raw, fmt
    if max(w, h) <= _MAX_IMAGE_SIDE and len(raw) <= _MAX_IMAGE_BYTES:
        return raw, fmt
    try:
        import io
        if getattr(im, "is_animated", False):
            im.seek(0)
        scale = min(1.0, _MAX_IMAGE_SIDE / float(max(w, h)))
        if scale < 1.0:
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        out_fmt = fmt if fmt in ("png", "jpeg") else "png"
        for attempt in range(6):
            buf = io.BytesIO()
            if out_fmt == "jpeg":
                im.convert("RGB").save(buf, "JPEG", quality=max(50, 88 - attempt * 8), optimize=True)
            else:
                im.save(buf, "PNG", optimize=True)
            data = buf.getvalue()
            if len(data) <= _MAX_IMAGE_BYTES:
                return data, out_fmt
            # A PNG still too heavy becomes a JPEG; a JPEG is shrunk further.
            if out_fmt == "png":
                out_fmt = "jpeg"
            else:
                im = im.resize((max(1, int(im.width * 0.8)), max(1, int(im.height * 0.8))), Image.LANCZOS)
        return data, out_fmt
    except Exception:
        return raw, fmt


def _doc_blocks(documents) -> list:
    """[{name, format, bytes|b64|path}] -> Converse document (or image) blocks.
    Bedrock rejects names with characters outside [A-Za-z0-9 ()\\[\\]-], so
    sanitize. An image format becomes an image block; image blocks carry no name,
    so a caller that needs the model to know the filename must also put it in the
    prompt text."""
    import base64
    import re
    blocks = []
    for d in documents or []:
        raw = d.get("bytes")
        if raw is None and d.get("b64"):
            raw = base64.b64decode(d["b64"])
        if raw is None and d.get("path"):
            with open(d["path"], "rb") as f:
                raw = f.read()
        if raw is None:
            raise RyaError("E_VALIDATION", "document needs one of: bytes, b64, path.")
        fmt = str(d.get("format") or "pdf").lower()
        if fmt in IMAGE_FORMATS:
            raw, fmt = _fit_image(raw, fmt)
            blocks.append({"image": {"format": fmt, "source": {"bytes": raw}}})
            continue
        name = re.sub(r"[^A-Za-z0-9 \-\(\)\[\]]", "-", str(d.get("name") or "document"))[:60] or "document"
        blocks.append({"document": {"format": fmt, "name": name,
                                    "source": {"bytes": raw}}})
    return blocks


_EMIT_TOOL = "emit_result"


# Models that refuse an explicit temperature (Opus 5 answers "`temperature` is
# deprecated for this model"). Learned on the first refusal, then left out.
_NO_TEMPERATURE: set = set()


def _temperature_refused(e: Exception) -> bool:
    msg = str(e)
    return "temperature" in msg and "deprecated" in msg


def _unwrap_result(js: dict, schema: Optional[dict]) -> dict:
    """Opus 5 sometimes nests the whole tool input under one `result` key. When the
    schema has no such property, the object inside is the answer."""
    props = (schema or {}).get("properties") or {}
    if set(js) == {"result"} and "result" not in props and isinstance(js["result"], dict):
        return js["result"]
    return js


def _bedrock(name, system, content, temperature, max_tokens, documents=None,
             schema=None) -> dict:
    """``schema`` set: the answer is requested as the input of one forced tool whose
    input schema IS that schema, and Bedrock hands it back already parsed. Free-text
    JSON from a long extraction (20k+ characters of AECB facilities, monthly bank
    rows) breaks on a single unescaped quote, and three attempts of that lose the
    whole document; a tool input is never malformed text."""
    client = _bedrock_client()
    model = _bedrock_model(name)
    inference = {"maxTokens": max_tokens or 1024}
    if temperature is not None and model not in _NO_TEMPERATURE:
        inference["temperature"] = temperature
    kw = {}
    if schema is not None:
        js = schema if (schema or {}).get("type") == "object" else {"type": "object", "properties": {}}
        kw["toolConfig"] = {"tools": [{"toolSpec": {
            "name": _EMIT_TOOL, "description": "Return the structured result.",
            "inputSchema": {"json": js}}}],
            "toolChoice": {"tool": {"name": _EMIT_TOOL}}}
    def call():
        return client.converse(
            modelId=model,
            system=[{"text": system}] if system else [],
            messages=[{"role": "user", "content": _doc_blocks(documents) + [{"text": content}]}],
            inferenceConfig=inference, **kw,
        )
    try:
        try:
            j = call()
        except Exception as e:
            if "temperature" not in inference or not _temperature_refused(e):
                raise
            _NO_TEMPERATURE.add(model)
            inference.pop("temperature")
            j = call()
    except RyaError:
        raise
    except Exception as e:
        raise _bedrock_error(e)
    blocks = j["output"]["message"]["content"]
    text = "".join(b.get("text", "") for b in blocks if "text" in b)
    u = j.get("usage") or {}
    out = {"text": text, "model": model, "provider": "bedrock", "stopReason": j.get("stopReason"),
           "usage": {"input": u.get("inputTokens"), "output": u.get("outputTokens")} if u else None}
    for b in blocks:
        tu = b.get("toolUse")
        if tu and tu.get("name") == _EMIT_TOOL and isinstance(tu.get("input"), dict):
            out["json"] = _unwrap_result(tu["input"], schema)
            if not text:
                out["text"] = json.dumps(tu["input"])
            break
    return out


def _bedrock_stream(name, system, content, temperature, max_tokens, on_token, documents=None) -> dict:
    client = _bedrock_client()
    model = _bedrock_model(name)
    inference = {"maxTokens": max_tokens or 1024}
    if temperature is not None and model not in _NO_TEMPERATURE:
        inference["temperature"] = temperature

    def call():
        return client.converse_stream(
            modelId=model,
            system=[{"text": system}] if system else [],
            messages=[{"role": "user", "content": _doc_blocks(documents) + [{"text": content}]}],
            inferenceConfig=inference,
        )
    try:
        try:
            resp = call()
        except Exception as e:
            if "temperature" not in inference or not _temperature_refused(e):
                raise
            _NO_TEMPERATURE.add(model)
            inference.pop("temperature")
            resp = call()
        parts, usage = [], None
        for ev in resp["stream"]:
            if "contentBlockDelta" in ev:
                chunk = ev["contentBlockDelta"].get("delta", {}).get("text", "")
                if chunk:
                    parts.append(chunk)
                    on_token(chunk)
            elif "metadata" in ev:
                u = ev["metadata"].get("usage") or {}
                usage = {"input": u.get("inputTokens"), "output": u.get("outputTokens")}
    except RyaError:
        raise
    except Exception as e:
        raise _bedrock_error(e)
    return {"text": "".join(parts), "model": model, "provider": "bedrock", "usage": usage}


def _merge_adjacent_roles(msgs: list) -> list:
    """Converse requires strict role alternation; a multi-tool turn produces
    consecutive user messages (one toolResult each). Merge their content lists."""
    merged = []
    for m in msgs:
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"].extend(m["content"])
        else:
            merged.append(m)
    return merged


def _bedrock_chat(name, system, messages, tools, temperature, max_tokens) -> dict:
    import re

    client = _bedrock_client()
    model = _bedrock_model(name)
    # Bedrock tool names must match [a-zA-Z0-9_-]+ but RWAP tool ids are dotted
    # (crm.lookup). Sanitize outbound, translate back on the returned calls.
    name_map = {}

    def _safe(n):
        s = re.sub(r"[^A-Za-z0-9_-]", "_", str(n))
        name_map[s] = n
        return s

    bmsgs = []
    for m in messages:
        if m["role"] == "tool":
            bmsgs.append({"role": "user", "content": [{"toolResult": {
                "toolUseId": m.get("toolUseId", "call_1"),
                "content": [{"text": _stringify(m["content"])}]}}]})
        elif m["role"] == "assistant" and m.get("toolCalls"):
            content = []
            if m.get("content"):
                content.append({"text": m["content"] if isinstance(m["content"], str)
                                else _stringify(m["content"])})
            for c in m["toolCalls"]:
                content.append({"toolUse": {"toolUseId": c.get("id", "call_1"),
                                            "name": _safe(c.get("name")),
                                            "input": c.get("input") or {}}})
            bmsgs.append({"role": "assistant", "content": content})
        else:
            bmsgs.append({"role": m["role"], "content": [{"text": m["content"] if isinstance(m["content"], str)
                                                          else _stringify(m["content"])}]})
    kwargs = {
        "modelId": model,
        "system": [{"text": system}] if system else [],
        "messages": _merge_adjacent_roles(bmsgs),
        "inferenceConfig": {"maxTokens": max_tokens or 1024,
                            **({"temperature": temperature} if temperature is not None else {})},
    }
    if tools:
        kwargs["toolConfig"] = {"tools": [{"toolSpec": {
            "name": _safe(t["name"]), "description": t.get("description") or t["name"],
            "inputSchema": {"json": t.get("input_schema") or {"type": "object"}}}} for t in tools]}
    try:
        j = client.converse(**kwargs)
    except RyaError:
        raise
    except Exception as e:
        raise _bedrock_error(e)
    blocks = j["output"]["message"]["content"]
    text = "".join(b.get("text", "") for b in blocks if "text" in b)
    calls = [{"id": b["toolUse"].get("toolUseId"),
              "name": name_map.get(b["toolUse"].get("name"), b["toolUse"].get("name")),
              "input": b["toolUse"].get("input", {})} for b in blocks if "toolUse" in b]
    u = j.get("usage") or {}
    return {"text": text, "toolCalls": calls, "model": model, "provider": "bedrock",
            "usage": {"input": u.get("inputTokens"), "output": u.get("outputTokens")} if u else None}


# ---- tool-calling chat (the governed agent loop's model step) --------------
def _mock_chat(messages: list, tools: Optional[list]) -> dict:
    """Deterministic agent-loop driver for offline tests: call the first tool
    once (if any and not already called this turn), otherwise answer."""
    already_called = any(m.get("role") == "tool" for m in messages)
    if tools and not already_called:
        t = tools[0]
        # echo the last user content as the tool input, so the call is meaningful
        user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), {})
        arg = user if isinstance(user, dict) else {"query": str(user)}
        return {"text": "", "toolCalls": [{"id": "call_1", "name": t["name"], "input": arg}],
                "model": "mock-llm", "provider": "mock", "usage": None}
    tool_outs = [m.get("content") for m in messages if m.get("role") == "tool"]
    return {"text": f"[mock-llm] done. observed {len(tool_outs)} tool result(s).",
            "toolCalls": [], "model": "mock-llm", "provider": "mock", "usage": None}


def chat(*, messages: list, tools: Optional[list] = None, system: str = "",
         model_default: str = "mock-llm", provider: str = "auto",
         temperature: Optional[float] = None, max_tokens: Optional[int] = None) -> dict:
    """One model turn that may request tool calls. Returns
    ``{text, toolCalls:[{id,name,input}], model, provider, usage}``.

    ``messages`` is a list of ``{role: user|assistant|tool, content, [name]}``.
    The mock provider drives a deterministic call-one-tool-then-answer loop;
    real providers use the native tool-use / function-calling format."""
    effective = resolve_provider(provider)
    if effective == "bedrock":
        return _bedrock_chat(model_default, system, messages, tools, temperature, max_tokens)
    if effective == "anthropic":
        return _anthropic_chat(model_default, system, messages, tools, temperature, max_tokens)
    if effective == "openai":
        return _openai_chat(model_default, system, messages, tools, temperature, max_tokens)
    if effective == "adapter":
        # Keyless path: no provider key, only the Platform Token; fails closed.
        from . import adapter as _adapter
        return _adapter.adapter_chat(model_default, system, messages, tools, temperature, max_tokens)
    return _mock_chat(messages, tools)


def _anthropic_chat(name, system, messages, tools, temperature, max_tokens) -> dict:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "anthropic provider but ANTHROPIC_API_KEY is not set.",
                       hint="Set ANTHROPIC_API_KEY or use the mock provider.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_LLM_MODEL", _DEFAULT_ANTHROPIC)
    amsgs = []
    for m in messages:
        if m["role"] == "tool":
            amsgs.append({"role": "user", "content": [{"type": "tool_result",
                          "tool_use_id": m.get("toolUseId", "call_1"),
                          "content": _stringify(m["content"])}]})
        elif m["role"] == "assistant" and m.get("toolCalls"):
            # Reconstruct the tool_use content blocks so the following
            # tool_result messages have their matching tool_use (required by
            # Anthropic; without this a multi-tool ctx.llm.run turn 400s).
            content = []
            if m.get("content"):
                content.append({"type": "text", "text": m["content"] if isinstance(m["content"], str)
                                else _stringify(m["content"])})
            for c in m["toolCalls"]:
                content.append({"type": "tool_use", "id": c.get("id", "call_1"),
                                "name": c.get("name"), "input": c.get("input") or {}})
            amsgs.append({"role": "assistant", "content": content})
        else:
            amsgs.append({"role": m["role"], "content": m["content"] if isinstance(m["content"], str)
                          else _stringify(m["content"])})
    payload = {"model": model, "max_tokens": max_tokens or 1024, "system": system, "messages": amsgs}
    if tools:
        payload["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                             "input_schema": t.get("input_schema", {"type": "object"})} for t in tools]
    if temperature is not None:
        payload["temperature"] = temperature
    j = _http_json("https://api.anthropic.com/v1/messages",
                   {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}, payload)
    text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
    calls = [{"id": b.get("id"), "name": b.get("name"), "input": b.get("input", {})}
             for b in j.get("content", []) if b.get("type") == "tool_use"]
    u = j.get("usage") or {}
    return {"text": text, "toolCalls": calls, "model": model, "provider": "anthropic",
            "usage": {"input": u.get("input_tokens"), "output": u.get("output_tokens")} if u else None}


def _openai_chat(name, system, messages, tools, temperature, max_tokens) -> dict:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RyaError("E_VALIDATION", "openai provider but OPENAI_API_KEY is not set.",
                       hint="Set OPENAI_API_KEY or use the mock provider.")
    model = name if name not in _PLACEHOLDER_NAMES else os.environ.get("RYA_OPENAI_MODEL", _DEFAULT_OPENAI)
    omsgs = [{"role": "system", "content": system}]
    for m in messages:
        if m["role"] == "tool":
            omsgs.append({"role": "tool", "tool_call_id": m.get("toolUseId", "call_1"),
                          "content": _stringify(m["content"])})
        elif m["role"] == "assistant" and m.get("toolCalls"):
            # Attach the assistant's tool_calls so the following tool messages
            # have their matching call (required by OpenAI).
            omsgs.append({"role": "assistant", "content": m.get("content") or None,
                          "tool_calls": [{"id": c.get("id", "call_1"), "type": "function",
                                          "function": {"name": c.get("name"),
                                                       "arguments": json.dumps(c.get("input") or {})}}
                                         for c in m["toolCalls"]]})
        else:
            omsgs.append({"role": m["role"], "content": m["content"] if isinstance(m["content"], str)
                          else _stringify(m["content"])})
    payload = {"model": model, "messages": omsgs}
    if tools:
        payload["tools"] = [{"type": "function", "function": {
            "name": t["name"], "description": t.get("description", ""),
            "parameters": t.get("input_schema", {"type": "object"})}} for t in tools]
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = max_tokens
    j = _http_json("https://api.openai.com/v1/chat/completions",
                   {"Authorization": f"Bearer {key}", "content-type": "application/json"}, payload)
    msg = j["choices"][0]["message"]
    calls = [{"id": c["id"], "name": c["function"]["name"],
              "input": json.loads(c["function"].get("arguments") or "{}")}
             for c in (msg.get("tool_calls") or [])]
    u = j.get("usage") or {}
    return {"text": msg.get("content") or "", "toolCalls": calls, "model": model, "provider": "openai",
            "usage": {"input": u.get("prompt_tokens"), "output": u.get("completion_tokens")} if u else None}
