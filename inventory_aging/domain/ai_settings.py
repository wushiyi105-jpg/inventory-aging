"""BYOK runtime model settings for inventory aging (single-row SQLite).

Resolution is intentionally per field and happens on every call: non-empty
external environment values win for that field; otherwise the saved SQLite
value is used.  Nothing is copied into ``os.environ``.
"""

from __future__ import annotations

import base64
import hashlib
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from inventory_aging.domain.model import ModelConfig, ModelConfigError, probe_model
from inventory_aging.domain.store import db_path

ModelError = ModelConfigError
ModelNotConfigured = ModelConfigError

_ENV_NAMES = {
    "base_url": ("LLM_BASE_URL", "INVENTORY_AGING_MODEL_BASE_URL"),
    "model": ("LLM_MODEL", "INVENTORY_AGING_MODEL_NAME"),
    "api_key": ("LLM_API_KEY", "INVENTORY_AGING_MODEL_API_KEY"),
    "timeout": ("LLM_TIMEOUT_SECONDS", "INVENTORY_AGING_MODEL_TIMEOUT"),
}


def _secret() -> bytes:
    salt = os.getenv("INVENTORY_AGING_SETTINGS_SECRET", "inventory-aging-local-settings")
    return hashlib.sha256(salt.encode("utf-8")).digest()


def _xor(data: bytes) -> bytes:
    key = _secret()
    return bytes(byte ^ key[index % len(key)] for index, byte in enumerate(data))


def seal(value: str) -> str:
    nonce = uuid.uuid4().bytes
    return "v1:" + base64.urlsafe_b64encode(nonce + _xor(value.encode("utf-8"))).decode("ascii")


def unseal(token: str) -> str:
    if not token.startswith("v1:"):
        raise ValueError("unsupported sealed key format")
    raw = base64.urlsafe_b64decode(token[3:].encode("ascii"))
    if len(raw) < 17:
        raise ValueError("sealed key is truncated")
    return _xor(raw[16:]).decode("utf-8")


def mask_key(value: str) -> str:
    if not value:
        return ""
    return "••••" + (value[-4:] if len(value) >= 4 else value)


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or db_path()
        if self.path.parent != Path("."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    base_url TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    key_sealed TEXT NOT NULL DEFAULT '',
                    timeout REAL NOT NULL DEFAULT 60,
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(ai_settings)").fetchall()
            }
            if "timeout" not in columns:
                conn.execute(
                    "ALTER TABLE ai_settings ADD COLUMN timeout REAL NOT NULL DEFAULT 60"
                )
            conn.execute("INSERT OR IGNORE INTO ai_settings (id, updated_at) VALUES (1, '')")
            conn.commit()

    def _row(self) -> tuple[str, str, str, float, str]:
        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                "SELECT base_url, model, key_sealed, timeout, updated_at "
                "FROM ai_settings WHERE id = 1"
            ).fetchone()
        return row or ("", "", "", 60.0, "")

    def _saved_key(self) -> str:
        sealed = self._row()[2]
        if not sealed:
            return ""
        try:
            return unseal(sealed)
        except ValueError:
            return ""

    def save(
        self,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        _, _, sealed, saved_timeout, _ = self._row()
        if api_key is not None and api_key.strip():
            sealed = seal(api_key.strip())
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE ai_settings SET base_url = ?, model = ?, key_sealed = ?, "
                "timeout = ?, updated_at = ? WHERE id = 1",
                (
                    base_url.strip(),
                    model.strip(),
                    sealed,
                    float(saved_timeout if timeout is None else timeout),
                    stamp,
                ),
            )
            conn.commit()
        return self.view()

    def clear_key(self) -> dict[str, Any]:
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE ai_settings SET key_sealed = '', updated_at = ? WHERE id = 1",
                (stamp,),
            )
            conn.commit()
        return self.view()

    def resolved(self) -> dict[str, Any]:
        base_url, model, _, timeout, updated = self._row()
        saved = {
            "base_url": base_url.strip(),
            "model": model.strip(),
            "api_key": self._saved_key(),
            "timeout": str(timeout or 60),
        }
        values: dict[str, str] = {}
        sources: dict[str, str] = {}
        saved_flags: dict[str, bool] = {}
        for field, names in _ENV_NAMES.items():
            value = ""
            source = "database" if saved[field] else "default"
            for name in names:
                external = os.environ.get(name, "").strip()
                if external:
                    value = external
                    source = f"environment:{name}"
                    break
            if not value:
                value = saved[field]
            values[field] = value
            sources[field] = source
            saved_flags[field] = bool(saved[field])
        try:
            timeout_value = float(values["timeout"] or 60)
        except ValueError:
            timeout_value = 60.0
            sources["timeout"] = "default:invalid-environment"
        return {
            "base_url": values["base_url"],
            "model": values["model"],
            "api_key": values["api_key"],
            "timeout": timeout_value,
            "sources": sources,
            "saved": saved_flags,
            "updated_at": updated,
        }

    def view(self) -> dict[str, Any]:
        resolved = self.resolved()
        key = resolved["api_key"]
        saved_key = self._saved_key()
        fields = {
            "base_url": {
                "value": resolved["base_url"],
                "source": resolved["sources"]["base_url"],
                "saved": resolved["saved"]["base_url"],
            },
            "model": {
                "value": resolved["model"],
                "source": resolved["sources"]["model"],
                "saved": resolved["saved"]["model"],
            },
            "api_key": {
                "masked": mask_key(key),
                "has_key": bool(key),
                "source": resolved["sources"]["api_key"],
                "saved_masked": mask_key(saved_key),
                "saved": resolved["saved"]["api_key"],
            },
            "timeout": {
                "value": resolved["timeout"],
                "source": resolved["sources"]["timeout"],
                "saved": resolved["saved"]["timeout"],
            },
        }
        overall = "environment"
        if not any(
            field["source"].startswith("environment") for field in fields.values()
        ):
            overall = "database" if any(resolved["saved"].values()) else "default"
        return {
            "base_url": resolved["base_url"],
            "model": resolved["model"],
            "key_masked": mask_key(key),
            "has_key": bool(key),
            "updated_at": resolved["updated_at"],
            "source": overall,
            "fields": fields,
        }


def save_settings(
    base_url: str,
    model: str,
    api_key: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not base_url.strip() or not model.strip():
        raise ValueError("base_url 与 model 均不能为空")
    return SettingsStore().save(base_url, model, api_key, timeout)


def clear_key() -> dict[str, Any]:
    return SettingsStore().clear_key()


def settings_view() -> dict[str, Any]:
    return SettingsStore().view()


def effective_config() -> ModelConfig:
    resolved = SettingsStore().resolved()
    if not resolved["base_url"] or not resolved["model"]:
        raise ModelConfigError(
            "模型地址或模型名未配置；请在设置页保存，或设置 LLM_BASE_URL / LLM_MODEL"
        )
    return ModelConfig(
        base_url=resolved["base_url"],
        api_key=resolved["api_key"],
        model=resolved["model"],
        timeout=float(resolved["timeout"]),
    )


def probe_saved() -> dict[str, Any]:
    result = probe_model()
    if result.get("status") == "failed":
        raise ModelError(str(result.get("detail", "probe failed")))
    return result


def apply_env() -> None:
    """Deprecated compatibility no-op; configuration is resolved on every call."""
    return None


__all__ = [
    "SettingsStore",
    "apply_env",
    "clear_key",
    "effective_config",
    "mask_key",
    "probe_saved",
    "save_settings",
    "seal",
    "settings_view",
    "unseal",
]