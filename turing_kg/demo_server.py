from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from turing_kg.demo import (
    build_demo_bundle,
    build_frontend_config,
    build_graph_snapshot,
    build_review_snapshot,
)
from turing_kg.io_utils import read_json


PRESET_QUERIES = [
    {
        "id": "biography",
        "label": "核心人物与生平",
        "description": "围绕 Alan Turing 的生平节点快速检查图谱主线。",
        "query": "MATCH p=(t:Person {name:'Alan Turing'})-[r:BORN_IN|DIED_IN|EDUCATED_AT|WORKED_AT|HAS_TIME]->(o) RETURN p LIMIT 50",
    },
    {
        "id": "war",
        "label": "战争与机器系统",
        "description": "查看二战语境下的人物、组织和机器系统关系。",
        "query": "MATCH p=(t:Person {name:'Alan Turing'})-[r:PARTICIPATED_IN|WORKED_ON|DEVELOPED]->(o) RETURN p LIMIT 50",
    },
    {
        "id": "derived",
        "label": "派生事实",
        "description": "检查 has_time、has_role、influenced_by 等派生边。",
        "query": "MATCH p=(s)-[r:HAS_TIME|HAS_ROLE|INFLUENCED_BY]->(o) RETURN p LIMIT 80",
    },
    {
        "id": "evidence",
        "label": "来源证据",
        "description": "从 ArchiveItem 追到 mentions/source_of 证据边。",
        "query": "MATCH p=(a:ArchiveItem)-[r:MENTIONS|SOURCE_OF]->(o) RETURN p LIMIT 80",
    },
]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


class DemoWorkbenchService:
    def __init__(self, output_dir: str | Path, *, static_root: str | Path | None = None) -> None:
        self.output_dir = Path(output_dir)
        self.static_root = Path(static_root) if static_root else repo_root() / "frontend" / "dist"
        if not self.static_root.exists():
            raise FileNotFoundError(
                "frontend build not found at frontend/dist; run "
                "`npm --prefix frontend install` and `npm --prefix frontend run build` first."
            )

    def demo_payload(self) -> dict[str, Any]:
        bundle = self._load_bundle()
        config = self._load_frontend_config(bundle)
        neo4j = config.get("neo4j", {})
        return {
            "title": bundle.get("title", "Alan Turing 知识图谱展示"),
            "output_dir_label": bundle.get("output_dir_label", self.output_dir.name),
            "demo_bundle": bundle,
            "corpus_summary": bundle.get("corpus_summary", {}),
            "frontend_config": config,
            "urls": {
                "neo4j_browser": neo4j.get("browser_url", "http://localhost:7474"),
                "neo4j_bolt": neo4j.get("bolt_url", "bolt://localhost:7687"),
            },
        }

    def review_payload(self) -> dict[str, Any]:
        return read_json(self.output_dir / "review_snapshot.json", default=None) or build_review_snapshot(self.output_dir)

    def graph_snapshot_payload(self) -> dict[str, Any]:
        return read_json(self.output_dir / "graph_snapshot.json", default=None) or build_graph_snapshot(self.output_dir)

    def report_payload(self) -> dict[str, Any]:
        bundle = self._load_bundle()
        metrics = bundle.get("metrics", {})
        coverage = bundle.get("relation_coverage", {})
        return {
            "output_dir_label": bundle.get("output_dir_label", self.output_dir.name),
            "report_excerpt": bundle.get("report_excerpt", ""),
            "artifacts": bundle.get("artifacts", {}),
            "metrics": {
                "triple_precision": metrics.get("triple_precision", {}),
                "mention_detection": metrics.get("mention_detection", {}),
                "entity_linking_topk": metrics.get("entity_linking_topk", {}),
                "sameas_quality": metrics.get("sameas_quality", {}),
                "nil_linking_quality": metrics.get("nil_linking_quality", {}),
            },
            "coverage": {
                "question_count": coverage.get("question_count", 0),
                "fully_covered_before_derivation": coverage.get("fully_covered_before_derivation", 0),
                "fully_covered_after_derivation": coverage.get("fully_covered_after_derivation", 0),
            },
            "preset_queries": PRESET_QUERIES,
            "key_takeaways": self._build_key_takeaways(bundle),
        }

    def _load_bundle(self) -> dict[str, Any]:
        return read_json(self.output_dir / "demo_bundle.json", default=None) or build_demo_bundle(self.output_dir)

    def _load_frontend_config(self, bundle: dict[str, Any]) -> dict[str, Any]:
        return read_json(self.output_dir / "frontend_config.json", default=None) or build_frontend_config(
            output_dir_label=bundle.get("output_dir_label", self.output_dir.name),
        )

    @staticmethod
    def _build_key_takeaways(bundle: dict[str, Any]) -> list[str]:
        summary = bundle.get("pipeline_summary", {})
        metrics = bundle.get("metrics", {})
        relation_coverage = metrics.get("relation_coverage", {})
        return [
            f"CQ 完整覆盖 {relation_coverage.get('fully_covered_after_derivation', 0)}/{relation_coverage.get('question_count', 0)}。",
            f"显式事实 {summary.get('fused_facts', 0)} 条，派生事实 {summary.get('derived_facts', 0)} 条。",
            f"实体链接 Top-K 命中率 {_format_ratio(metrics.get('entity_linking_topk', {}).get('topk_hit_rate'))}。",
            f"sameAs 自动接受 {summary.get('sameas_auto_accept', 0)} 条，NIL 聚类 {len(bundle.get('examples', {}).get('nil_clusters', []))} 组样例可讲。",
        ]


def _format_ratio(value: Any) -> str:
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        return "-"
    return f"{ratio * 100:.0f}%"


def create_demo_server(
    *,
    host: str,
    port: int,
    output_dir: str | Path,
    static_root: str | Path | None = None,
) -> ThreadingHTTPServer:
    service = DemoWorkbenchService(output_dir, static_root=static_root)
    static_root_path = service.static_root.resolve()

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, file_path: Path, status: int = HTTPStatus.OK) -> None:
            body = file_path.read_bytes()
            content_type, _ = mimetypes.guess_type(file_path.name)
            self.send_response(status)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _resolve_static_path(self) -> Path | None:
            raw_path = urlparse(self.path).path
            path = unquote(raw_path)
            if path in {"/", ""}:
                candidate = static_root_path / "index.html"
            else:
                candidate = (static_root_path / path.lstrip("/")).resolve()
                if not candidate.exists() and "." not in Path(path).name:
                    candidate = static_root_path / "index.html"
            if not candidate.exists() or not candidate.is_file():
                return None
            if not candidate.is_relative_to(static_root_path):
                return None
            return candidate

        def do_GET(self) -> None:  # noqa: N802
            url_path = urlparse(self.path).path
            if url_path == "/health":
                self._send_json({"status": "ok"})
                return
            if url_path == "/api/demo":
                self._send_json(service.demo_payload())
                return
            if url_path == "/api/review":
                self._send_json(service.review_payload())
                return
            if url_path == "/api/graph-snapshot":
                self._send_json(service.graph_snapshot_payload())
                return
            if url_path == "/api/report":
                self._send_json(service.report_payload())
                return
            static_path = self._resolve_static_path()
            if static_path is not None:
                self._send_file(static_path)
                return
            self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def serve_demo(
    *,
    host: str,
    port: int,
    output_dir: str | Path,
    static_root: str | Path | None = None,
) -> None:
    server = create_demo_server(host=host, port=port, output_dir=output_dir, static_root=static_root)
    print(f"serving demo on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
