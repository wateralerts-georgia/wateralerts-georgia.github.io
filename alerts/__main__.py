"""Handles new sign-ups, then emails everyone whose street has a new outage.

This runs in a public repo, so logs are public: never print an address, a street
someone follows, or an exception message that could contain one.
"""

import hashlib
import os
import smtplib
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from alerts import requests_by_mail as mail_requests
from alerts import notice, streets
from alerts.gwp import CITIES, fetch_outages, outage_code, outage_key, outage_text
from alerts.mail import DailyLimitReached, Inbox, Outbox
from alerts.store import Store

SAVE_EVERY = 20


def recipient_id(address: str) -> str:
    return hashlib.sha256(address.encode()).hexdigest()[:16]


def handle_requests(inbox: Inbox, outbox: Outbox, store: Store, own_address: str) -> None:
    messages = inbox.unread()
    replies, skipped = [], 0
    for _, _, msg in messages:
        try:
            address = mail_requests.sender_of(msg)
            if not address or address == own_address or mail_requests.is_automatic(msg):
                continue
            request = mail_requests.parse(msg)
        except Exception:
            skipped += 1
            continue
        if request:
            replies.append((address, *mail_requests.apply(request, address, store.subscribers)))
    store.save()
    for reply in replies:
        try:
            outbox.send(*reply)
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError):
            skipped += 1
    if messages:
        inbox.mark_read(messages)
    print(f"[INFO] {len(messages)} new messages, {len(replies)} handled, {skipped} skipped")


def send_alerts(city_id: int, outages: list[dict], outbox: Outbox, store: Store) -> list[str]:
    problems = []
    delivered = 0
    now = datetime.now(notice.TBILISI)
    try:
        for outage in outages:
            details = notice.read(outage, now)
            if notice.is_over(details, now):
                continue
            text = outage_text(outage)
            key = outage_key(outage)
            code = outage_code(outage)
            # Notices about a delay often drop the street list, so follow the outage's code.
            told_before = {
                person
                for entry in store.sent.values()
                if code and entry["code"] == code
                for person in entry["to"]
            }
            for address, followed in store.subscribers.items():
                already = store.sent.get(key, {}).get("to", [])
                if recipient_id(address) in already:
                    continue
                matched = [
                    s["street"]
                    for s in followed
                    if s["city"] == city_id and streets.mentions(text, s["street"])
                ]
                if not matched and recipient_id(address) not in told_before:
                    continue
                try:
                    outbox.send(address, *notice.compose(outage, details, CITIES[city_id], matched))
                except DailyLimitReached:
                    raise
                except Exception as e:
                    problems.append(f"an alert could not be sent: {type(e).__name__}")
                    continue
                entry = store.sent.setdefault(key, {"code": code, "to": [], "time": time.time()})
                entry["to"].append(recipient_id(address))
                delivered += 1
                if delivered % SAVE_EVERY == 0:
                    store.save()
    except DailyLimitReached:
        problems.append("Gmail's daily sending limit was reached; some alerts are waiting")
    finally:
        store.save()
    print(f"[INFO] {CITIES[city_id]}: {len(outages)} outages, {delivered} alerts sent")
    return problems


def run() -> list[str]:
    outages, problems = {}, []
    for city_id in CITIES:
        outages[city_id], failed = fetch_outages(city_id)
        problems += failed

    address = os.getenv("ALERTS_EMAIL", "").strip().lower()
    password = "".join(os.getenv("ALERTS_APP_PASSWORD", "").split())
    if not address or not password:
        print(f"[INFO] read {sum(map(len, outages.values()))} outages; email is not set up yet")
        return problems

    store = Store(Path(os.environ["STATE_DIR"]))
    with Outbox(address, password) as outbox:
        try:
            with Inbox(address, password) as inbox:
                handle_requests(inbox, outbox, store, address)
        except Exception as e:
            problems.append(f"sign-ups could not be handled: {describe(e)}")
        for city_id, found in outages.items():
            problems += send_alerts(city_id, found, outbox, store)
    return problems


def describe(error: Exception) -> str:
    frame = traceback.extract_tb(error.__traceback__)[-1]
    return f"{type(error).__name__} at {Path(frame.filename).name}:{frame.lineno}"


def main() -> int:
    try:
        problems = run()
    except Exception as e:
        problems = [describe(e)]
    for problem in dict.fromkeys(problems):
        print(f"::error::{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
