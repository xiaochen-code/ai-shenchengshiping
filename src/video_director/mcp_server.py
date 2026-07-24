"""A small, dependency-free MCP stdio server for AI agents.

The server deliberately uses the same SQLite repositories as the web app.  It
only creates normal queued runs, so the existing Worker remains the sole
component that can call paid providers.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from video_director.config import Settings
from video_director.db import Database
from video_director.repos import ArtifactRepository, ProductRepository, RunRepository

SERVER_NAME = "ouzhi-video-director"
SERVER_VERSION = "0.1.0"

TOOLS = [
    {
        "name": "list_products",
        "description": "列出可用于生成视频、且已经人工确认的产品。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "create_video",
        "description": "为一个已确认产品创建一条 15 秒视频任务。创建会产生后续模型费用；任务由现有本地 Worker 执行。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "产品 ID；与 sku 二选一。"},
                "sku": {"type": "string", "description": "产品 SKU；与 product_id 二选一。"},
                "creative_request": {"type": "string", "description": "可选的创意偏好。"},
            },
            "anyOf": [{"required": ["product_id"]}, {"required": ["sku"]}],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_video_task",
        "description": "读取视频任务的状态、阶段、错误和完成视频地址。",
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "string", "description": "视频任务 ID。"}},
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_video_tasks",
        "description": "列出最近创建的视频任务。",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            "additionalProperties": False,
        },
    },
]


class VideoDirectorMcp:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        database = Database(settings.data_dir / "app.db")
        database.migrate()
        self.products = ProductRepository(database, settings.data_dir)
        self.runs = RunRepository(database)
        self.artifacts = ArtifactRepository(database)

    def _product_summary(self, product: dict[str, object]) -> dict[str, object]:
        return {
            "id": product["id"], "name": product["name"], "sku": product["sku"],
            "model_number": product["model_number"], "color": product["color"],
            "updated_at": product["updated_at"],
        }

    def _task_summary(self, run: dict[str, object]) -> dict[str, object]:
        run_id = str(run["id"])
        video = self.artifacts.latest(run_id, "final.mp4")
        return {
            "run_id": run_id,
            "product_id": run["product_id"],
            "status": run["status"],
            "current_stage": run["current_stage"],
            "created_at": run["created_at"],
            "error_code": run.get("error_code"),
            "error_message": run.get("error_message"),
            "video_path": str(video["relative_path"]) if video else None,
            "video_url": f"http://127.0.0.1:8765/runs/{run_id}/video" if video else None,
        }

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "list_products":
            result: Any = [self._product_summary(item) for item in self.products.list_confirmed()]
        elif name == "create_video":
            product_id = str(arguments.get("product_id") or "").strip()
            sku = str(arguments.get("sku") or "").strip()
            if not product_id and sku:
                product = self.products.find_by_identifier(sku)
                if product is None:
                    raise ValueError("未找到对应 SKU 的产品")
                product_id = str(product["id"])
            if not product_id:
                raise ValueError("必须提供 product_id 或 sku")
            self.settings.assert_budget_profile()
            snapshot = self.products.snapshot(product_id)
            run_id = self.runs.create(product_id, snapshot, str(arguments.get("creative_request") or ""))
            result = {"run_id": run_id, "status": "queued", "task_url": f"http://127.0.0.1:8765/runs/{run_id}"}
        elif name == "get_video_task":
            run = self.runs.get(str(arguments.get("run_id") or ""))
            result = self._task_summary(run)
            result["stages"] = [
                {"name": item["stage_name"], "status": item["status"], "attempts": item["attempt_count"]}
                for item in self.runs.list_stages(str(run["id"]))
            ]
        elif name == "list_video_tasks":
            limit = int(arguments.get("limit", 20))
            if not 1 <= limit <= 100:
                raise ValueError("limit 必须在 1 到 100 之间")
            result = [self._task_summary(item) for item in self.runs.list_recent()[:limit]]
        else:
            raise ValueError(f"未知工具：{name}")
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result}


def response(request_id: object, result: dict[str, Any]) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}, ensure_ascii=False)


def error(request_id: object, code: int, message: str) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}, ensure_ascii=False)


def run_stdio() -> None:
    server = VideoDirectorMcp(Settings.load())
    for raw_line in sys.stdin:
        try:
            request = json.loads(raw_line)
            method = request["method"]
            request_id = request.get("id")
            if method == "initialize":
                result = {"protocolVersion": request.get("params", {}).get("protocolVersion", "2025-03-26"), "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = request.get("params", {})
                result = server.call_tool(str(params.get("name") or ""), dict(params.get("arguments") or {}))
            elif method == "notifications/initialized":
                continue
            else:
                raise ValueError(f"不支持的 MCP 方法：{method}")
            if request_id is not None:
                print(response(request_id, result), flush=True)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            if "request" in locals() and request.get("id") is not None:
                print(error(request.get("id"), -32602, str(exc)), flush=True)
