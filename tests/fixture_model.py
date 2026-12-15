"""Deterministic stand-in for the runtime model, shared by tests and smoke scripts."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from inventory_aging.domain import spec


def pick_ids(facts: dict[str, Any]) -> list[str]:
    ids: list[str] = list(facts["blocking_ids"])
    for item in facts["items"]:
        if len(ids) >= spec.SELECT_MIN:
            break
        if item["item_id"] not in ids:
            ids.append(item["item_id"])
    return ids[: spec.SELECT_MAX]


def _recommendation(item: dict[str, Any]) -> str:
    return (
        f"{item['sku_id']} 经库龄与覆盖测算，得分{item['score_text']}，"
        f"占候选总分{item['share_text']}，{item['signal_text']}，"
        f"建议{item['action_label']}，列"
        f"{'优先执行' if item['blocking'] else '跟进'}项。"
    )


def _execution(item: dict[str, Any]) -> str:
    return (
        f"在{item['warehouse_name']}清点{item['action_qty']} 件并锁定库位，"
        f"按{item['action_label']}排期，7 天内回传执行结果。"
    )


def _note(item: dict[str, Any]) -> str:
    return (
        f"{item['item_id']} 只覆盖本批在库件数，边界以库存台账与仓容为准，"
        "须与仓储主管、计划员分别确认。"
    )


def _explanation(facts: dict[str, Any], part: dict[str, Any]) -> str:
    owners = [item["sku_id"] for item in facts["items"] if item["parts"][part["part_key"]] > 0]
    skus = "、".join(dict.fromkeys(owners)) or "本类无 SKU"
    return (
        f"{part['label']}合计{part['score_text']}，占候选总分{part['share_text']}，"
        f"涉及 {skus}；执行时先核对该类原始记录，再决定是否扩大处置范围。"
    )


def _summary(facts: dict[str, Any]) -> str:
    anchors = facts["anchors"]
    head = (
        f"本轮处置覆盖{anchors['aged_text']}，{anchors['value_text']}，"
        f"{anchors['share_text']}，{anchors['warehouse_text']}；"
        f"{anchors['clear_text']}，程序整理{anchors['items_text']}，"
        f"其中{anchors['blocking_text']}，分布为{anchors['distribution_text']}。"
    )
    body = (
        "处置动作由程序按库龄分桶、资金占用、需求覆盖与业务约束四类证据先算定，"
        "模型只负责取舍执行顺序与执行步骤；优先项按得分从高到低排列，"
        "临近保质的清仓项不因总分低而跳过，跟进项在优先项完成后按序处理。"
    )
    tail = "全部动作须回传执行结果，不构成报废、销毁或责任认定依据。"
    text = head + body
    while len(text) < spec.LIMITS["summary"][0] + 10:
        text += tail
    return text


def build_output(facts: dict[str, Any]) -> dict[str, Any]:
    by_id = {item["item_id"]: item for item in facts["items"]}
    findings = [
        {
            "item_id": item_id,
            "action_code": by_id[item_id]["action_code"],
            "recommendation": _recommendation(by_id[item_id]),
            "value_text": by_id[item_id]["value_text"],
            "execution": _execution(by_id[item_id]),
            "evidence": by_id[item_id]["evidence"],
            "note": _note(by_id[item_id]),
        }
        for item_id in pick_ids(facts)
    ]
    composition = [
        {
            "part_key": part["part_key"],
            "label": part["label"],
            "explanation": _explanation(facts, part),
            "score_text": part["score_text"],
        }
        for part in facts["composition"]
    ]
    checks = [
        "优先执行项已全部纳入清单，顺序按得分从高到低排列。",
        "每条执行步骤都写明仓库、件数与回传时限，便于仓库逐条执行。",
    ]
    risks = [
        "月需求取自统计窗口内的出库均值，需求突增会让覆盖月数被低估。",
        "仓容与调拨成本为台账口径，执行前需与仓储主管复核实际可接收量。",
    ]
    return {
        "summary": _summary(facts),
        "findings": findings,
        "composition": composition,
        "checks": checks,
        "risks": risks,
    }


def envelope(output: dict[str, Any] | str) -> dict[str, Any]:
    content = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    return {
        "id": "chatcmpl-synthetic",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
    }


class _Handler(BaseHTTPRequestHandler):
    output: dict[str, Any] = {}
    queue: list[dict[str, Any] | str] = []
    calls: list[dict[str, Any]] = []
    exchanges: list[dict[str, Any]] = []

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).calls.append(body)
        content = type(self).queue.pop(0) if type(self).queue else type(self).output
        response = envelope(content)
        type(self).exchanges.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization", ""),
                "request": body,
                "response": response,
            }
        )
        payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class StubModel:
    """Local OpenAI-compatible endpoint returning one canned disposal plan."""

    def __init__(self, output: dict[str, Any]) -> None:
        self.output = output
        self.queue: list[dict[str, Any] | str] = []
        self.calls: list[dict[str, Any]] = []
        self.exchanges: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> StubModel:
        handler = type(
            "Handler",
            (_Handler,),
            {
                "output": self.output,
                "queue": self.queue,
                "calls": self.calls,
                "exchanges": self.exchanges,
            },
        )
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"
