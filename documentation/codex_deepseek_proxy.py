# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║           OpenAI Codex → DeepSeek Translation Proxy                        ║
║                                                                            ║
║  This proxy intercepts the OpenAI Responses API calls from Codex CLI       ║
║  and translates them into DeepSeek Chat Completions API calls.            ║
║                                                                            ║
║  How it works:                                                             ║
║    Codex CLI ──POST /responses──► Proxy ──POST /chat/completions──► DeepSeek ║
║                  (OpenAI format)              (DeepSeek format)            ║
║                                                                            ║
║  Setup:                                                                    ║
║    1. Start proxy:  python codex_deepseek_proxy.py                        ║
║    2. Configure Codex:  base_url = "http://127.0.0.1:8080/v1"             ║
║    3. Run Codex normally — all API calls go through DeepSeek              ║
║                                                                            ║
║  Translation covers:                                                       ║
║    • Responses API → Chat Completions format                              ║
║    • Tool definitions → function-calling JSON schema                      ║
║    • Tool calls/results in conversation                                   ║
║    • SSE streaming                                                       ║
║    • System prompt + user messages                                       ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import json
import sys
import os
import time
import uuid
import re
import threading
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse
from typing import Optional
import logging

# Add project root for .env loading
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import Config

# ══════════════════════════════════════════════════════════════════════════════
# OpenAI SDK client pointed at DeepSeek
# ══════════════════════════════════════════════════════════════════════════════

from openai import OpenAI

deepseek = OpenAI(
    api_key=Config.DEEPSEEK_API_KEY,
    base_url=Config.DEEPSEEK_BASE_URL,
)

DEEPSEEK_MODEL = Config.get_model()  # e.g. "deepseek-v4-pro"

# ══════════════════════════════════════════════════════════════════════════════
# Translation: Responses API Request → Chat Completions Messages
# ══════════════════════════════════════════════════════════════════════════════

def translate_input_items(input_items: list) -> list:
    """
    Convert OpenAI Responses API input items into Chat Completions messages.

    Responses API input items can be:
      {"role": "system", "content": "..."}
      {"role": "user", "content": "..."}
      {"role": "assistant", "content": "..."}
      {"type": "function_call", "call_id": "...", "name": "...", "arguments": "..."}
      {"type": "function_call_output", "call_id": "...", "output": "..."}
      {"type": "message", "role": "user", "content": [...]}

    Chat Completions messages:
      {"role": "system|user|assistant|tool", "content": "...", "tool_calls": [...], "tool_call_id": "..."}
    """
    messages = []
    pending_tool_calls = {}  # call_id → assistant message index

    for item in input_items:
        if not isinstance(item, dict):
            continue

        item_type = item.get("type", "")

        # ── Standard message roles ──────────────────────────────────────
        if item_type in ("message", "") and "role" in item:
            role = item["role"]
            content = item.get("content", "")

            # Handle list content (e.g., text + image)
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
                if image_parts:
                    content = [{"type": "text", "text": " ".join(text_parts)}] + image_parts
                else:
                    content = " ".join(text_parts)

            messages.append({"role": role, "content": content})

        # ── Function call from assistant ─────────────────────────────────
        elif item_type == "function_call":
            call_id = item.get("call_id", str(uuid.uuid4()))
            tool_name = item.get("name", "")
            args = item.get("arguments", "{}")
            if isinstance(args, dict):
                args = json.dumps(args)

            messages.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "arguments": args,
                    }
                }]
            })
            pending_tool_calls[call_id] = len(messages) - 1

        # ── Function call output (tool result) ───────────────────────────
        elif item_type == "function_call_output":
            call_id = item.get("call_id", "")
            output = item.get("output", "")
            if isinstance(output, dict):
                output = json.dumps(output)

            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": str(output),
            })

        # ── Item references (should be resolved by now) ──────────────────
        elif item_type == "item_reference":
            pass  # Already handled by conversation context

    return messages


def translate_tools(tools_raw) -> list:
    """
    Convert OpenAI Responses API tool format to Chat Completions function-calling format.

    Responses API format:
      [{"type": "function", "name": "...", "description": "...", "parameters": {...}},
       {"type": "namespace", "name": "file", "tools": [...]}]

    Chat Completions format:
      [{"type": "function", "function": {"name": "...", "description": "...", "parameters": {...}}}]
    """
    result = []

    for tool in (tools_raw or []):
        if not isinstance(tool, dict):
            continue

        t_type = tool.get("type", "")

        # Standard function tool — wrap in {"function": {...}}
        if t_type == "function":
            fn_def = {
                "type": "function",
                "function": {
                    "name": tool.get("name", ""),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {}),
                }
            }
            # Handle strict mode
            if "strict" in tool:
                fn_def["function"]["strict"] = tool["strict"]
            result.append(fn_def)

        # Namespace tools (e.g., file.* ) — flatten into individual functions
        elif t_type == "namespace":
            namespace = tool.get("name", "")
            namespace_tools = tool.get("tools", [])
            for nt in namespace_tools:
                if isinstance(nt, dict) and nt.get("type") == "function":
                    full_name = f"{namespace}_{nt.get('name', '')}" if namespace else nt.get("name", "")
                    fn_def = {
                        "type": "function",
                        "function": {
                            "name": full_name,
                            "description": nt.get("description", ""),
                            "parameters": nt.get("parameters", {}),
                        }
                    }
                    result.append(fn_def)

        # Tool search — skip (not supported by DeepSeek, handled via system prompt)
        elif t_type in ("tool_search", "web_search", "custom"):
            pass

    return result


def translate_response_to_sse(deepseek_response, request_id: str) -> str:
    """
    Convert a DeepSeek Chat Completions response into OpenAI Responses API SSE format.

    The Responses API SSE stream starts with response.created, then outputs
    output_item.added / output_text.delta / output_item.done events,
    and ends with response.completed.

    DeepSeek response:
      {"choices": [{"message": {"content": "...", "tool_calls": [...]}}], ...}
    """
    choice = deepseek_response.choices[0]
    msg = choice.message
    response_id = f"resp_{request_id}"
    msg_item_id = f"msg_{request_id}"

    lines = []

    # ═══════════════════════════════════════════════════════════════════════
    # Event 1: response.created — MUST be first
    # ═══════════════════════════════════════════════════════════════════════
    created = {
        "type": "response.created",
        "response": {
            "id": response_id,
            "object": "response",
            "status": "in_progress",
            "model": deepseek_response.model,
            "output": [],
        },
    }
    lines.append(f"event: response.created")
    lines.append(f"data: {json.dumps(created)}")
    lines.append("")

    # ═══════════════════════════════════════════════════════════════════════
    # Event 2: response.in_progress
    # ═══════════════════════════════════════════════════════════════════════
    in_progress = {
        "type": "response.in_progress",
        "response": {"id": response_id, "object": "response", "status": "in_progress"},
    }
    lines.append(f"event: response.in_progress")
    lines.append(f"data: {json.dumps(in_progress)}")
    lines.append("")

    # ═══════════════════════════════════════════════════════════════════════
    # Handle TEXT content — emit output_item.added + delta events
    # ═══════════════════════════════════════════════════════════════════════
    if msg.content:
        text = msg.content

        # Emit response.output_item.added for the message
        item_added = {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {
                "id": msg_item_id,
                "type": "message",
                "role": "assistant",
                "status": "in_progress",
                "content": [],
            },
        }
        lines.append(f"event: response.output_item.added")
        lines.append(f"data: {json.dumps(item_added)}")
        lines.append("")

        # Emit content_part.added
        part_added = {
            "type": "response.content_part.added",
            "item_id": msg_item_id,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": ""},
        }
        lines.append(f"event: response.content_part.added")
        lines.append(f"data: {json.dumps(part_added)}")
        lines.append("")

        # Stream text in chunks
        chunk_size = max(1, len(text) // 15)
        pos = 0
        while pos < len(text):
            chunk = text[pos:pos + chunk_size]
            pos += chunk_size
            delta = {
                "type": "response.output_text.delta",
                "item_id": msg_item_id,
                "output_index": 0,
                "content_index": 0,
                "delta": chunk,
            }
            lines.append(f"event: response.output_text.delta")
            lines.append(f"data: {json.dumps(delta)}")
            lines.append("")

        # Emit output_text.done
        text_done = {
            "type": "response.output_text.done",
            "item_id": msg_item_id,
            "output_index": 0,
            "content_index": 0,
            "text": text,
        }
        lines.append(f"event: response.output_text.done")
        lines.append(f"data: {json.dumps(text_done)}")
        lines.append("")

        # Emit content_part.done
        part_done = {
            "type": "response.content_part.done",
            "item_id": msg_item_id,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": text},
        }
        lines.append(f"event: response.content_part.done")
        lines.append(f"data: {json.dumps(part_done)}")
        lines.append("")

        # Emit output_item.done for the message
        item_done = {
            "type": "response.output_item.done",
            "output_index": 0,
            "item": {
                "id": msg_item_id,
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text}],
            },
        }
        lines.append(f"event: response.output_item.done")
        lines.append(f"data: {json.dumps(item_done)}")
        lines.append("")

    # ═══════════════════════════════════════════════════════════════════════
    # Handle TOOL CALLS — emit output_item.added + output_item.done per call
    # ═══════════════════════════════════════════════════════════════════════
    if msg.tool_calls:
        for idx, tc in enumerate(msg.tool_calls):
            call_id = tc.id or f"call_{request_id}_{idx}"

            # Emit output_item.added for the function_call
            fn_added = {
                "type": "response.output_item.added",
                "output_index": idx + 1,
                "item": {
                    "id": call_id,
                    "type": "function_call",
                    "call_id": call_id,
                    "name": tc.function.name,
                    "arguments": "",
                    "status": "in_progress",
                },
            }
            lines.append(f"event: response.output_item.added")
            lines.append(f"data: {json.dumps(fn_added)}")
            lines.append("")

            # Emit function_call_arguments.delta
            args = tc.function.arguments or "{}"
            args_delta = {
                "type": "response.function_call_arguments.delta",
                "item_id": call_id,
                "output_index": idx + 1,
                "delta": args,
            }
            lines.append(f"event: response.function_call_arguments.delta")
            lines.append(f"data: {json.dumps(args_delta)}")
            lines.append("")

            # Emit function_call_arguments.done
            args_done = {
                "type": "response.function_call_arguments.done",
                "item_id": call_id,
                "output_index": idx + 1,
                "arguments": args,
            }
            lines.append(f"event: response.function_call_arguments.done")
            lines.append(f"data: {json.dumps(args_done)}")
            lines.append("")

            # Emit output_item.done for the function_call
            fn_done = {
                "type": "response.output_item.done",
                "output_index": idx + 1,
                "item": {
                    "id": call_id,
                    "type": "function_call",
                    "call_id": call_id,
                    "name": tc.function.name,
                    "arguments": args,
                    "status": "completed",
                },
            }
            lines.append(f"event: response.output_item.done")
            lines.append(f"data: {json.dumps(fn_done)}")
            lines.append("")

    # ═══════════════════════════════════════════════════════════════════════
    # Event: response.completed — MUST be last before [DONE]
    # ═══════════════════════════════════════════════════════════════════════
    usage = deepseek_response.usage
    output_items = []
    if msg.content:
        output_items.append({
            "id": msg_item_id, "type": "message", "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": msg.content}],
        })
    if msg.tool_calls:
        for idx, tc in enumerate(msg.tool_calls):
            output_items.append({
                "id": tc.id, "type": "function_call",
                "call_id": tc.id, "name": tc.function.name,
                "arguments": tc.function.arguments, "status": "completed",
            })

    completed = {
        "type": "response.completed",
        "response": {
            "id": response_id,
            "object": "response",
            "status": "completed",
            "model": deepseek_response.model,
            "output": output_items,
            "usage": {
                "input_tokens": usage.prompt_tokens if usage else 0,
                "output_tokens": usage.completion_tokens if usage else 0,
                "total_tokens": usage.total_tokens if usage else 0,
            } if usage else None,
        },
    }
    lines.append(f"event: response.completed")
    lines.append(f"data: {json.dumps(completed)}")
    lines.append("")

    # ── Final [DONE] marker ─────────────────────────────────────────────
    lines.append(f"data: [DONE]")
    lines.append("")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# HTTP Proxy Server
# ══════════════════════════════════════════════════════════════════════════════

logging.basicConfig(level=logging.INFO, format="%(asctime)s [Proxy] %(message)s")
logger = logging.getLogger("CodexDeepSeekProxy")

request_counter = {"count": 0}


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """Multi-threaded HTTP server — handles concurrent requests."""
    daemon_threads = True  # Threads die when main process exits


class ProxyHandler(BaseHTTPRequestHandler):
    """Handles incoming HTTP requests from Codex CLI, translates to DeepSeek."""

    def log_message(self, format, *args):
        logger.info(f"{self.client_address[0]} - {format % args}")

    def do_POST(self):
        """Handle POST requests — the main translation endpoint."""
        parsed = urlparse(self.path)
        path = parsed.path

        # ── Route: /v1/responses → DeepSeek Chat Completions ────────────
        if path == "/v1/responses" or path == "/responses":
            self._handle_responses()

        # ── Route: /v1/chat/completions — direct pass-through for testing ──
        elif path == "/v1/chat/completions" or path == "/chat/completions":
            self._handle_direct_chat()

        # ── Route: /backend-api/codex/* → pass through ──
        elif "/backend-api/codex" in path:
            self._handle_pass_through(path)

        else:
            self.send_error(404, f"Unknown POST path: {path}")

    def do_GET(self):
        """Handle GET — health check, models list."""
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok", "proxy": "Codex→DeepSeek"}).encode())
        elif path == "/v1/models" or path == "/models":
            self._handle_models()
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        """CORS preflight."""
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    # ══════════════════════════════════════════════════════════════════════════
    # Core Translation: /v1/responses → /chat/completions
    # ══════════════════════════════════════════════════════════════════════════

    def _handle_responses(self):
        """Translate Responses API → DeepSeek Chat Completions."""
        request_counter["count"] += 1
        req_id = str(request_counter["count"])

        # ── Read request body ───────────────────────────────────────────
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length else b"{}"
        logger.info(f"📥 Request #{req_id}: {len(body)} bytes → {self.path}")

        try:
            request_data = json.loads(body)
        except json.JSONDecodeError:
            self.send_error(400, "Invalid JSON")
            return

        # ── Extract fields from Responses API request ───────────────────
        instructions = request_data.get("instructions", "")
        input_items = request_data.get("input", [])
        tools_raw = request_data.get("tools", [])
        model_name = request_data.get("model", DEEPSEEK_MODEL)
        reasoning = request_data.get("reasoning", {})
        temperature = request_data.get("temperature", 0.3)

        logger.info(f"  Model: {model_name} | Tools: {len(tools_raw)} | Input items: {len(input_items)}")

        # ── TRANSLATE ───────────────────────────────────────────────────
        # Step 1: Convert input items to messages
        messages = translate_input_items(input_items)

        # Step 2: Add system prompt from instructions
        if instructions:
            messages.insert(0, {"role": "system", "content": instructions})

        # Step 3: If no messages, add a placeholder
        if not messages:
            messages = [{"role": "user", "content": "Hello"}]

        # Step 4: Convert tools to function-calling format
        tools = translate_tools(tools_raw)

        logger.info(f"  Translated → {len(messages)} messages, {len(tools)} tools")

        # ── Call DeepSeek ───────────────────────────────────────────────
        try:
            kwargs = {
                "model": DEEPSEEK_MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": min(Config.MAX_TOKENS * 2, 8192),
            }
            # Enable reasoning for DeepSeek V4 models (thinking tokens are separate)
            # Use extra_body to pass DeepSeek-specific thinking params
            if "v4" in DEEPSEEK_MODEL:
                kwargs["extra_body"] = {
                    "thinking": {"type": "enabled"},
                    "reasoning_effort": "medium",  # medium = balanced thinking vs output
                }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"

            response = deepseek.chat.completions.create(**kwargs)

            # ── Translate response back to Responses SSE format ─────────
            sse_output = translate_response_to_sse(response, req_id)

            # ── Send response ───────────────────────────────────────────
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("x-request-id", f"ds-proxy-{req_id}")
            self.end_headers()
            self.wfile.write(sse_output.encode())
            self.wfile.flush()

            logger.info(f"✅ Response #{req_id}: {response.usage}")

        except Exception as e:
            logger.error(f"❌ DeepSeek API error on request #{req_id}: {e}")
            # Return error as SSE so client doesn't hang
            error_sse = (
                f"event: error\n"
                f"data: {json.dumps({'type': 'error', 'error': {'message': str(e), 'type': 'api_error'}})}\n\n"
                f"data: [DONE]\n\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(error_sse.encode())
            self.wfile.flush()

    def _handle_models(self):
        """Return available DeepSeek models."""
        models_data = {
            "object": "list",
            "data": [
                {
                    "id": "deepseek-v4-pro",
                    "object": "model",
                    "created": 1720000000,
                    "owned_by": "deepseek",
                },
                {
                    "id": "deepseek-v4-flash",
                    "object": "model",
                    "created": 1720000000,
                    "owned_by": "deepseek",
                },
            ],
        }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(models_data).encode())

    def _handle_direct_chat(self):
        """Handle direct Chat Completions API calls (bypass translation)."""
        request_counter["count"] += 1
        req_id = str(request_counter["count"])

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length else b"{}"
        logger.info(f"📥 Direct Chat #{req_id}: {len(body)} bytes")

        try:
            chat_data = json.loads(body)
            # Replace model if needed
            chat_data["model"] = DEEPSEEK_MODEL
            response = deepseek.chat.completions.create(**chat_data)

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(response.model_dump_json().encode())
            logger.info(f"✅ Direct Chat #{req_id} OK")
        except Exception as e:
            logger.error(f"❌ Direct Chat error: {e}")
            self.send_error(502, str(e))

    def _handle_pass_through(self, path):
        """Pass-through for non-Responses API endpoints."""
        self.send_error(501, f"Endpoint not proxied: {path}")


# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════

def start_proxy(host="127.0.0.1", port=8080):
    """Start the translation proxy server."""
    if not Config.DEEPSEEK_API_KEY:
        print("[ERROR] DEEPSEEK_API_KEY not set in .env")
        return

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║   🔄 Codex → DeepSeek Translation Proxy                     ║
║                                                            ║
║   Proxy running at: http://{host}:{port}                       ║
║   Model:            {DEEPSEEK_MODEL}                    ║
║                                                            ║
║   Configure Codex CLI:                                     ║
║     codex config set base_url http://{host}:{port}/v1         ║
║     codex config set api_key sk-any-value                  ║
║                                                            ║
║   Press Ctrl+C to stop                                     ║
╚══════════════════════════════════════════════════════════════╝
""")

    server = ThreadingHTTPServer((host, port), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 Proxy stopped.")
        server.shutdown()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Codex → DeepSeek Translation Proxy")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on")
    args = parser.parse_args()

    start_proxy(host=args.host, port=args.port)
