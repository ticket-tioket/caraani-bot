"""Issue の本文から実行内容を読み取り、環境変数として後続の手順に渡す。
- 本文は GITHUB_EVENT_PATH のイベントファイルから読む(ログに出る環境変数は使わない)。
- メールアドレスとパスワードは、ログ上で伏せる指定(::add-mask::)を先に出す。
"""
import json
import os
import re
import sys

KEYS = {
    "mail": "CARAANI_ID",
    "password": "CARAANI_PASSWORD",
    "event": "EVENT_TITLE",
    "reception": "RECEPTION_LABEL",
    "slots": "SLOTS",
    "rounds": "ROUNDS",
    "interval": "INTERVAL",
    "dry_run": "DRY_RUN",
}
REQUIRED = ["mail", "password", "event", "slots", "rounds"]


def main() -> int:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        body = (json.load(f).get("issue") or {}).get("body") or ""

    fields = {}
    for line in body.splitlines():
        m = re.match(r"^\s*([a-z_]+)\s*:\s?(.*?)\s*$", line)
        if m and m.group(1) in KEYS and m.group(1) not in fields:
            fields[m.group(1)] = m.group(2)

    # 伏せる指定を、値を使う前に出す
    for k in ("mail", "password"):
        if fields.get(k):
            print(f"::add-mask::{fields[k]}")

    missing = [k for k in REQUIRED if not fields.get(k)]
    if missing:
        print(f"[失敗] Issueの本文に足りない項目があります: {', '.join(missing)}")
        return 1

    fields["dry_run"] = "1" if fields.get("dry_run", "true").lower() in ("true", "1", "yes") else "0"
    fields.setdefault("reception", "3次受付")
    fields.setdefault("interval", "2")

    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
        for k, name in KEYS.items():
            if fields.get(k) is not None:
                env.write(f"{name}={fields[k]}\n")

    print("実行内容を読み取りました(メールアドレスとパスワードは表示しません)")
    print(f"  イベント : {fields['event']}")
    print(f"  受付     : {fields['reception']}")
    print(f"  周回数   : {fields['rounds']} / 待ち時間 {fields['interval']}秒")
    print(f"  モード   : {'テスト実行(確認画面で止める)' if fields['dry_run'] == '1' else '本番'}")
    print(f"  申込枠   : {len(fields['slots'].split(','))}件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
