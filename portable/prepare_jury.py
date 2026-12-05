"""从授权的百炼 CSV 生成仅用于本地打包的模型配置。"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from smartclass.jury import is_beijing_dashscope  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="百炼北京业务空间 CSV")
    parser.add_argument("--output", type=Path, required=True, help="临时的 model.json 输出位置")
    parser.add_argument("--distribution", action="store_true", help="生成不带应用内期限的分发配置")
    args = parser.parse_args()
    target = args.output.resolve()
    if (target.name != "model.json" or target.is_relative_to(ROOT)
            and not target.is_relative_to(ROOT / "build")):
        parser.error("请将 model.json 写到仓库外或 build 目录下。")

    try:
        with args.csv.open(encoding="utf-8-sig", newline="") as source:
            rows = [row for row in csv.reader(source) if row]
        data = dict(rows)
        if len(data) != len(rows):
            raise ValueError
        url, key = data["dashScope"].strip(), data["apiKey"].strip()
        if not is_beijing_dashscope(url) or not key:
            raise ValueError
    except (OSError, ValueError, KeyError, csv.Error):
        parser.error("无法读取有效的百炼北京业务空间 CSV。")

    profile = {"url": url, "key": key}
    if not args.distribution:
        expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=15)
        profile["expires"] = expires.isoformat()
        beijing = timezone(timedelta(hours=8))
        print("评委包应用有效期至 " + expires.astimezone(beijing).isoformat(timespec="seconds"))
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as output:
        json.dump(profile, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
