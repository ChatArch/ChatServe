"""Typed, read-only access to the selected operator's ChatEnv profile."""
from __future__ import annotations

import json
import os
from pathlib import Path

from chatenv import BaseEnvConfig, EnvField, EnvStore, get_paths


class ChatServeConfig(BaseEnvConfig):
    _storage_dir = "ChatServe"
    _title = "ChatServe"
    _aliases = ["chatserve"]
    CHATSERVE_ORIGINS = EnvField("CHATSERVE_ORIGINS", desc="Comma-separated trusted browser origins.")
    CHATSERVE_USERNAME = EnvField("CHATSERVE_USERNAME", desc="One operator username.")
    CHATSERVE_PASSWORD_HASH = EnvField("CHATSERVE_PASSWORD_HASH", is_sensitive=True, desc="bcrypt verifier.")
    CHATSERVE_AUTH = EnvField("CHATSERVE_AUTH", default="bcrypt", desc="bcrypt or glance.")

    @classmethod
    def test(cls):
        print("ChatServe configuration schema loaded.")


def read_config(home: Path | None = None, *, require_glance: bool = False) -> dict:
    paths = get_paths(home)
    store = EnvStore(paths.envs_dir)
    fields = store.load_active(ChatServeConfig)

    def value(key, default=""):
        name = "CHATSERVE_" + key
        return os.environ.get(name, fields.get(name, default))

    user, password_hash = value("USERNAME"), value("PASSWORD_HASH")
    mode = value("AUTH", "bcrypt")
    if require_glance and mode != "glance":
        raise ValueError("Use the shared Glance operator to mount ChatServe.")
    if mode == "glance":
        from chatglance.config import ChatGlanceConfig
        source = store.load_active(ChatGlanceConfig)
        accounts = json.loads(source.get("CHATGLANCE_LOGIN_ACCOUNTS", "{}"))
        matches = [record for record in accounts.values() if record.get("username") == user]
        if len(matches) != 1:
            raise ValueError("Configured Glance operator is absent or ambiguous.")
        password_hash = matches[0]["password_hash"]
    elif mode != "bcrypt":
        raise ValueError("Unknown credential source.")
    origins = [x.strip().rstrip("/") for x in value("ORIGINS").split(",")]
    if not user or not password_hash or not all(origins):
        raise ValueError("Configure one operator, a credential source and trusted origins.")
    return dict(home=paths.home_dir, origins=origins, username=user, password_hash=password_hash)
