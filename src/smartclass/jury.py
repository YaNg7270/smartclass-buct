"""读取评委和分发包随附的模型配置。"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .runtime import bundled_file, is_distribution_build


def is_beijing_dashscope(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return (parts.scheme == "https" and parts.netloc == host
                and parts.path.rstrip("/") == "/api/v1" and not parts.query and not parts.fragment
                and (host == "dashscope.aliyuncs.com" or host.endswith(".cn-beijing.maas.aliyuncs.com")))
    except ValueError:
        return False


def apply_jury_profile(cfg) -> None:
    if os.environ.get("SCLS_GATEWAY_URL") or os.environ.get("SCLS_GATEWAY_KEY"):
        return
    if cfg.asr.provider != "gateway" or any(
            section.gateway_url or section.gateway_key for section in (cfg.asr, cfg.vision, cfg.digest)):
        return

    distribution = is_distribution_build()
    path = bundled_file("distribution" if distribution else "jury", "model.json")
    if path is None or not path.is_file():
        return
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
        expires = None if distribution else datetime.fromisoformat(profile["expires"])
        url, key = profile["url"], profile["key"]
        if ((expires is not None and expires.utcoffset() is None)
                or not isinstance(url, str) or not is_beijing_dashscope(url)
                or not isinstance(key, str) or not key.strip()):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        cfg.jury_service = "unavailable"
        return
    if expires is not None and datetime.now(timezone.utc) >= expires:
        cfg.jury_service = "expired"
        return

    cfg.asr.protocol = "dashscope"
    cfg.asr.gateway_url = url
    cfg.asr.gateway_key = key
    cfg.asr.model = "qwen-audio-3.1-asr-flash"
    cfg.vision.model = cfg.digest.model = "qwen4-max"
    cfg.vision.inherit_key = cfg.digest.inherit_key = True
    cfg.jury_service = "active"
