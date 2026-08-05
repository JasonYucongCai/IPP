# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║           OpenAI Codex → DeepSeek Translation Proxy (Flask v2)              ║
║                                                                            ║
║  A Flask-based proxy that translates Codex CLI API calls to DeepSeek.      ║
║  Flask handles concurrency natively (no threading bugs).                   ║
║                                                                            ║
║  Endpoints:                                                                ║
║    POST /v1/responses       — Responses API → Chat Completions             ║
║    POST /v1/chat/completions — Direct Chat Completions passthrough         ║
║    GET  /v1/models          — DeepSeek models list                         ║
║    GET  /health             — Health check                                 ║
║                                                                            ║
║  Usage:                                                                    ║
║    python codex_deepseek_proxy_v2.py                                       ║
║    python codex_deepseek_proxy_v2.py --port 9090                           ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import json
import sys
import os
import uuid
from pathlib import Path
from flask import Flask, request, Response, jsonify
import logging

# Add project root for .env loading
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import Config

# Check API key
if not Config.validate():
    sys.exit(1)

from openai import OpenAI

deepseek = OpenAI(
    api_key=Config.DEEPSEEK_API_KEY,
    base_url=Config.DEEPSEEK_BASE_URL,
)

# Use V4 Flash by default for the proxy (faster, cheaper, no reasoning overhead)
# Override via DEEPSEEK_PROXY_MODEL in .env
PROXY_MODEL = os.getenv("DEEPSEEK_PROXY_MODEL", "deepseek-v4-flash")

app = Flask(__name__)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [Proxy] %(message)s")
logger = logging.getLogger("CodexDeepSeekProxy")


# ══════════════════════════════════════════════════════════════════════════════
# Translation Functions
# ══════════════════════════════════════════════════════════════════════════════

def translate_input_items(input_items: list) -> list:
    """Convert Responses API input items into Chat Completions messages."""
    messages = []
    for item in (input_items or []):
        if not isinstance(item, dict):
            continue
        item_type = item.get("type", "")

        if item_type in ("message", "") and "role" in item:
            role = item["role"]
            content = item.get("content", "")
            if isinstance(content, list):
                text_parts = []
                image_parts = []
                for part in content:
                    if isinstance(part, dict):
                        if part.get("type") == "input_text":
                            text_parts.append(part.get("text", ""))
                        elif part.get("type") == "input_image":
                            image_parts.append({
                                "type": "image_url",
                                "image_url": {"url": part.get("image_url", "")}
                            })
                    elif isinstance(part, str):
                        text_parts.append(part)
                content = [{"type": "text", "text": " ".join(text_parts)}] + image_parts if image_parts else " ".join(text_parts)
            messages.append({"role": role, "content": content or ""})

        elif item_type == "function_call":
            call_id = item.get("call_id", str(uuid.uuid4()))
            tool_name = item.get("name", "")
            args = item.get("arguments", "{}")
            if isinstance(args, dict):
                args = json.dumps(args)
            messages.append({
                "role": "assistant", "content": None,
                "tool_calls": [{
                    "id": call_id, "type": "function",
                    "function": {"name": tool_name, "arguments": args}
                }]
            })

        elif item_type == "function_call_output":
            call_id = item.get("call_id", "")
            output = item.get("output", "")
            if isinstance(output, dict):
                output = json.dumps(output)
            messages.append({"role": "tool", "tool_call_id": call_id, "content": str(output)})

    return messages


def translate_tools(tools_raw) -> list:
    """Convert Codex ToolSpec → OpenAI function-calling format."""
    result = []
    for tool in (tools_raw or []):
        if not isinstance(tool, dict):
            continue
        t_type = tool.get("type", "")
        if t_type == "function":
            result.append({
                "type": "function",
                "function": {
                    "name": tool.get("name", ""),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {}),
                }
            })
        elif t_type == "namespace":
            ns = tool.get("name", "")
            for nt in tool.get("tools", []):
                if isinstance(nt, dict) and nt.get("type") == "function":
                    full_name = f"{ns}_{nt.get('name', '')}" if ns else nt.get("name", "")
                    result.append({
                        "type": "function",
                        "function": {
                            "name": full_name,
                            "description": nt.get("description", ""),
                            "parameters": nt.get("parameters", {}),
                        }
                    })
    return result


def deepseek_response_to_sse(response, request_id: str) -> str:
    """Convert DeepSeek ChatCompletion → OpenAI Responses API SSE stream."""
    choice = response.choices[0]
    msg = choice.message
    resp_id = f"resp_{request_id}"
    msg_id = f"msg_{request_id}"
    lines = []

    # Event: response.created
    lines += sse_event("response.created", {
        "type": "response.created",
        "response": {"id": resp_id, "object": "response", "status": "in_progress",
                     "model": response.model, "output": []}
    })

    # Event: response.in_progress
    lines += sse_event("response.in_progress", {
        "type": "response.in_progress",
        "response": {"id": resp_id, "object": "response", "status": "in_progress"}
    })

    # ── Text Content ─────────────────────────────────────────────────────
    if msg.content:
        text = msg.content

        # output_item.added
        lines += sse_event("response.output_item.added", {
            "type": "response.output_item.added", "output_index": 0,
            "item": {"id": msg_id, "type": "message", "role": "assistant",
                     "status": "in_progress", "content": []}
        })

        # content_part.added
        lines += sse_event("response.content_part.added", {
            "type": "response.content_part.added", "item_id": msg_id,
            "output_index": 0, "content_index": 0,
            "part": {"type": "output_text", "text": ""}
        })

        # Stream text in chunks
        chunk_size = max(1, len(text) // 15)
        for i in range(0, len(text), chunk_size):
            chunk = text[i:i + chunk_size]
            lines += sse_event("response.output_text.delta", {
                "type": "response.output_text.delta", "item_id": msg_id,
                "output_index": 0, "content_index": 0, "delta": chunk
            })

        # output_text.done
        lines += sse_event("response.output_text.done", {
            "type": "response.output_text.done", "item_id": msg_id,
            "output_index": 0, "content_index": 0, "text": text
        })

        # content_part.done
        lines += sse_event("response.content_part.done", {
            "type": "response.content_part.done", "item_id": msg_id,
            "output_index": 0, "content_index": 0,
            "part": {"type": "output_text", "text": text}
        })

        # output_item.done
        lines += sse_event("response.output_item.done", {
            "type": "response.output_item.done", "output_index": 0,
            "item": {"id": msg_id, "type": "message", "role": "assistant",
                     "status": "completed",
                     "content": [{"type": "output_text", "text": text}]}
        })

    # ── Tool Calls ────────────────────────────────────────────────────────
    if msg.tool_calls:
        for idx, tc in enumerate(msg.tool_calls):
            call_id = tc.id or f"call_{request_id}_{idx}"
            args = tc.function.arguments or "{}"

            # output_item.added
            lines += sse_event("response.output_item.added", {
                "type": "response.output_item.added", "output_index": idx + 1,
                "item": {"id": call_id, "type": "function_call",
                         "call_id": call_id, "name": tc.function.name,
                         "arguments": "", "status": "in_progress"}
            })

            # function_call_arguments.delta
            lines += sse_event("response.function_call_arguments.delta", {
                "type": "response.function_call_arguments.delta",
                "item_id": call_id, "output_index": idx + 1, "delta": args
            })

            # function_call_arguments.done
            lines += sse_event("response.function_call_arguments.done", {
                "type": "response.function_call_arguments.done",
                "item_id": call_id, "output_index": idx + 1, "arguments": args
            })

            # output_item.done
            lines += sse_event("response.output_item.done", {
                "type": "response.output_item.done", "output_index": idx + 1,
                "item": {"id": call_id, "type": "function_call",
                         "call_id": call_id, "name": tc.function.name,
                         "arguments": args, "status": "completed"}
            })

    # ── Response Completed ───────────────────────────────────────────────
    usage = response.usage
    output_items = []
    if msg.content:
        output_items.append({
            "id": msg_id, "type": "message", "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": msg.content}]
        })
    if msg.tool_calls:
        for idx, tc in enumerate(msg.tool_calls):
            output_items.append({
                "id": tc.id, "type": "function_call", "call_id": tc.id,
                "name": tc.function.name, "arguments": tc.function.arguments,
                "status": "completed"
            })

    lines += sse_event("response.completed", {
        "type": "response.completed",
        "response": {
            "id": resp_id, "object": "response", "status": "completed",
            "model": response.model, "output": output_items,
            "usage": {
                "input_tokens": usage.prompt_tokens if usage else 0,
                "output_tokens": usage.completion_tokens if usage else 0,
                "total_tokens": usage.total_tokens if usage else 0,
            } if usage else None
        }
    })

    # [DONE]
    lines.append("data: [DONE]\n\n")
    return "".join(lines)


def sse_event(event_type: str, data: dict) -> list:
    """Format a single SSE event."""
    return [
        f"event: {event_type}\n",
        f"data: {json.dumps(data)}\n",
        "\n"
    ]


# ══════════════════════════════════════════════════════════════════════════════
# Flask Routes
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/health")
def health():
    return jsonify({"status": "ok", "proxy": "Codex→DeepSeek", "model": PROXY_MODEL})


@app.route("/v1/models")
@app.route("/models")
def models():
    return jsonify({
        "object": "list",
        "data": [
            {"id": "deepseek-v4-pro", "object": "model", "created": 1720000000, "owned_by": "deepseek"},
            {"id": "deepseek-v4-flash", "object": "model", "created": 1720000000, "owned_by": "deepseek"},
        ]
    })


@app.route("/v1/responses", methods=["POST"])
@app.route("/responses", methods=["POST"])
def handle_responses():
    """Translate Responses API → DeepSeek Chat Completions."""
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"error": "Invalid JSON"}), 400

    instructions = data.get("instructions", "")
    input_items = data.get("input", [])
    tools_raw = data.get("tools", [])
    temperature = data.get("temperature", 0.3)

    # Translate
    messages = translate_input_items(input_items)
    if instructions:
        messages.insert(0, {"role": "system", "content": instructions})
    if not messages:
        messages = [{"role": "user", "content": "Hello"}]

    tools = translate_tools(tools_raw)
    logger.info(f"📥 /v1/responses: {len(messages)} msgs, {len(tools)} tools")

    try:
        kwargs = {
            "model": PROXY_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 8192,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        response = deepseek.chat.completions.create(**kwargs)
        sse_output = deepseek_response_to_sse(response, str(uuid.uuid4())[:8])

        logger.info(f"✅ Response: {response.usage}")
        return Response(sse_output, mimetype="text/event-stream",
                       headers={"X-Request-Id": f"ds-{uuid.uuid4().hex[:8]}",
                                "Cache-Control": "no-cache"})

    except Exception as e:
        logger.error(f"❌ API error: {e}")
        error_sse = (
            f"event: error\n"
            f"data: {json.dumps({'type': 'error', 'error': {'message': str(e), 'type': 'api_error'}})}\n\n"
            f"data: [DONE]\n\n"
        )
        return Response(error_sse, mimetype="text/event-stream", status=200)


@app.route("/v1/chat/completions", methods=["POST"])
@app.route("/chat/completions", methods=["POST"])
def handle_direct_chat():
    """Direct Chat Completions passthrough."""
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({"error": "Invalid JSON"}), 400

    data["model"] = PROXY_MODEL
    logger.info(f"📥 Direct chat: {len(data.get('messages',[]))} msgs")

    try:
        # Ensure sufficient token budget
        if "max_tokens" not in data or data.get("max_tokens", 0) < 256:
            data["max_tokens"] = 4096
        response = deepseek.chat.completions.create(**data)
        logger.info(f"✅ Direct chat OK: {response.usage}")
        return jsonify(response.model_dump())
    except Exception as e:
        logger.error(f"❌ Direct chat error: {e}")
        return jsonify({"error": str(e)}), 502


@app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "*"
    return response


# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║   🔄 Codex → DeepSeek Translation Proxy (Flask)              ║
║                                                            ║
║   Proxy:   http://{args.host}:{args.port}                       ║
║   Model:   {PROXY_MODEL}                    ║
║                                                            ║
║   Endpoints:                                               ║
║     POST /v1/responses        Responses → Chat Completions ║
║     POST /v1/chat/completions Direct passthrough           ║
║     GET  /v1/models           DeepSeek models              ║
║     GET  /health              Health check                 ║
║                                                            ║
║   Test:                                                    ║
║     curl http://{args.host}:{args.port}/health                 ║
║                                                            ║
║   Press Ctrl+C to stop                                     ║
╚══════════════════════════════════════════════════════════════╝
""")

    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
