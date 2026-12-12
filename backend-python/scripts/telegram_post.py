"""Post a one-off HTML message to the Telegram channel, optionally pinned (silently).

  python scripts/telegram_post.py telegram/sop_pinned.html --pin
Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID; to pin, the bot must be a channel admin
with the "Pin messages" right.
"""
import argparse, json, os, sys, urllib.request


def call(method: str, **params) -> dict:
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}"
    req = urllib.request.Request(url, data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--pin", action="store_true")
    a = ap.parse_args()
    text = open(a.file, encoding="utf-8").read().strip()
    chat = os.environ["TELEGRAM_CHANNEL_ID"]
    r = call("sendMessage", chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True)
    if not r.get("ok"):
        sys.exit(f"send failed: {r.get('description')}")
    mid = r["result"]["message_id"]
    print("sent message", mid)
    if a.pin:
        p = call("pinChatMessage", chat_id=chat, message_id=mid, disable_notification=True)
        if not p.get("ok"):
            sys.exit(f"sent, but pin failed: {p.get('description')} (make the bot an admin with 'Pin messages')")
        print("pinned")


if __name__ == "__main__":
    main()
