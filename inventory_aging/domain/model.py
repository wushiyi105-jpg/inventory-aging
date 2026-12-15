"""Runtime model client for the inventory disposal plan."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from inventory_aging.domain import spec

SYSTEM_PROMPT = """你是库存计划员的处置助手：程序已按库龄、资金占用、需求覆盖和业务约束
四类证据，为每个呆滞 SKU 算出处置动作（清仓/调拨/停采/待确认）与执行得分，并标出必须
优先执行的条目。你的核心任务是：从候选里挑出这一轮真正要执行的几条，写清处置建议与
执行步骤，并给出一句可执行的处置结论。

硬规则：
1. findings 写 4-6 条，item_id 必须取自输入 candidate_ids，不得自创、合并或改名；
   必须覆盖全部 blocking_ids。顺序即执行顺序：优先项在前、跟进项在后，第一条必须是
   输入 top_blocking 指定的得分最高的优先项。
2. action_code 与 value_text 必须照抄该条目在输入里的值，不得改写处置动作、数量或得分。
3. recommendation 写 25-110 字，说明这个 SKU 为什么这样处置，必须原样包含该条目的
   score_text、share_text 与 signal_text 三个锚点，不得引入新数字，也不得写“直接报废”
   “保证售罄”这类结论。
4. execution 写 12-140 字，给仓管和计划员可执行的步骤：须包含清点、复核、调拨、清仓、
   折价、促销、停采、冻结、复检、对账、通知、排期、锁定、移库、盘点中的至少一个动作词，
   带要处理的件数或天数，并点名仓库。
5. evidence 必须照抄该条目的 evidence，不得改写台账原文。
6. note 写 22-110 字，说明处置边界与向谁确认，并带上该条目 item_id。
7. composition 必须与输入 composition 一一对应：part_key、label、score_text 照抄，
   顺序一致；explanation 写 40-120 字，说明该类证据主要来自哪些 SKU、执行时先看什么。
8. summary 写 180-480 字，必须原样包含：呆滞 SKU 数、占用资金、占库存账面比例、
   涉及仓数、清仓项数、候选条数与优先条数（含优先/跟进的分布）。你只做取舍与解释，
   不改处置动作、不改得分、不改排序，不判责任，不承诺清空或售罄。
9. checks 写 2-4 条 15-80 字，risks 写 2-3 条 20-100 字，不得出现责任判定或清空承诺。"""


class ModelConfigError(RuntimeError):
    """Raised when runtime model configuration is missing."""


class ModelTimeout(RuntimeError):
    """Raised when the model call times out."""


class ModelHTTPError(RuntimeError):
    """Raised when the model endpoint returns a non-2xx response."""


class ModelOutputError(RuntimeError):
    """Raised when the model output cannot be parsed as the expected envelope."""


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    api_key: str
    model: str
    timeout: float = 60.0

    @classmethod
    def from_env(cls) -> ModelConfig:
        base_url = os.environ.get("INVENTORY_AGING_MODEL_BASE_URL", "").strip()
        api_key = os.environ.get("INVENTORY_AGING_MODEL_API_KEY", "").strip()
        model = os.environ.get("INVENTORY_AGING_MODEL_NAME", "").strip()
        if not base_url or not api_key or not model:
            raise ModelConfigError(
                "INVENTORY_AGING_MODEL_BASE_URL / INVENTORY_AGING_MODEL_API_KEY / "
                "INVENTORY_AGING_MODEL_NAME must be set"
            )
        timeout = float(os.environ.get("INVENTORY_AGING_MODEL_TIMEOUT", "60") or 60)
        return cls(base_url=base_url, api_key=api_key, model=model, timeout=timeout)


def resolve_config() -> ModelConfig:
    """Resolve the effective per-field configuration on every call."""
    from inventory_aging.domain.ai_settings import effective_config

    return effective_config()


class HttpTransport:
    """Single-shot JSON POST to an OpenAI-compatible chat endpoint."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.requests_made = 0

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = self.config.api_key.strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def post(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        payload = json.dumps(
            {"model": self.config.model, "messages": messages, "temperature": 0.2},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            self.config.base_url.rstrip("/") + "/chat/completions",
            data=payload,
            headers=self._headers(),
            method="POST",
        )
        self.requests_made += 1
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                body = response.read().decode("utf-8")
        except TimeoutError as exc:
            raise ModelTimeout("model call timed out") from exc
        except urllib.error.HTTPError as exc:
            raise ModelHTTPError(f"model endpoint returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ModelHTTPError(f"model endpoint unreachable: {exc.reason}") from exc
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise ModelOutputError("model response is not JSON") from exc


def build_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    top_blocking = next(
        item for item in facts["items"] if item["item_id"] == facts["blocking_ids"][0]
    )
    payload = {
        "as_of": facts["as_of"],
        "company": facts["company"],
        "policy": facts["policy"],
        "totals": facts["totals"],
        "counts": facts["counts"],
        "verdict": facts["verdict"],
        "warehouses": [
            {
                "warehouse_id": warehouse["warehouse_id"],
                "name": warehouse["name"],
                "capacity_used": warehouse["capacity_used"],
                "sku_count": warehouse["sku_count"],
                "capital": warehouse["capital"],
            }
            for warehouse in facts["warehouses"]
        ],
        "items": [
            {
                "item_id": item["item_id"],
                "sku_id": item["sku_id"],
                "sku_name": item["sku_name"],
                "warehouse_id": item["warehouse_id"],
                "warehouse_name": item["warehouse_name"],
                "action_code": item["action_code"],
                "action_label": item["action_label"],
                "action_qty": item["action_qty"],
                "blocking": item["blocking"],
                "score_text": item["score_text"],
                "share_text": item["share_text"],
                "signal_text": item["signal_text"],
                "metric_text": item["metric_text"],
                "value_text": item["value_text"],
                "evidence": item["evidence"],
            }
            for item in facts["items"]
        ],
        "candidate_ids": list(facts["item_ids"]),
        "blocking_ids": list(facts["blocking_ids"]),
        "top_blocking": top_blocking["item_id"],
        "composition": [
            {
                "part_key": part["part_key"],
                "label": part["label"],
                "score_text": part["score_text"],
                "share_text": part["share_text"],
                "formula": part["formula"],
            }
            for part in facts["composition"]
        ],
        "anchors": facts["anchors"],
        "output_schema": {
            "summary": "string",
            "findings": [
                {
                    "item_id": "string",
                    "action_code": "string",
                    "recommendation": "string",
                    "value_text": "string",
                    "execution": "string",
                    "evidence": "string",
                    "note": "string",
                }
            ],
            "composition": [
                {
                    "part_key": "string",
                    "label": "string",
                    "explanation": "string",
                    "score_text": "string",
                }
            ],
            "checks": ["string"],
            "risks": ["string"],
        },
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "下面是程序算出的库龄、资金占用、需求覆盖、处置动作、执行得分与证据构成，"
                "请只输出 JSON 对象，不要输出其他文字：\n"
                + json.dumps(payload, ensure_ascii=False, indent=2)
            ),
        },
    ]


def parse_envelope(payload: dict[str, Any]) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelOutputError("response misses choices[0].message.content") from exc
    if not isinstance(content, str) or not content.strip():
        raise ModelOutputError("model content is empty")
    return content.strip()


def parse_output(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1])
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError("model content is not a JSON object") from exc
    if not isinstance(data, dict):
        raise ModelOutputError("model output must be a JSON object")
    missing = [key for key in spec.OUTPUT_KEYS if key not in data]
    if missing:
        raise ModelOutputError(f"model output misses keys: {missing}")
    for key in ("findings", "composition", "checks", "risks"):
        if not isinstance(data[key], list):
            raise ModelOutputError(f"{key} must be an array")
    if not isinstance(data["summary"], str):
        raise ModelOutputError("summary must be a string")
    return data


def generate(config: ModelConfig, facts: dict[str, Any]) -> tuple[dict[str, Any], int]:
    transport = HttpTransport(config)
    raw = transport.post(build_messages(facts))
    output = parse_output(parse_envelope(raw))
    return output, transport.requests_made


def probe_model() -> dict[str, Any]:
    """Send one minimal request to verify the effective runtime configuration."""
    config = resolve_config()
    transport = HttpTransport(config)
    envelope = transport.post(
        [{"role": "user", "content": '只回复 {"status":"ok"}，不要输出其他文字。'}]
    )
    content = parse_envelope(envelope)
    return {"status": "ok", "detail": content[:80], "requests": transport.requests_made}
