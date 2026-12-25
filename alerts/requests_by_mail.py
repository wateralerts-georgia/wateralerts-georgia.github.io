"""Turns incoming emails into sign-ups and cancellations."""

import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import getaddresses

from alerts import streets
from alerts.gwp import CITIES

SIGN_UP_PREFIX = "gwp alerts"
STOP_WORDS = {"stop", "unsubscribe", "სტოპ", "შეჩერება", "გაუქმება"}
MAX_STREETS = 10


@dataclass
class SignUp:
    city: int
    street: str


@dataclass
class Stop:
    pass


def sender_of(msg: EmailMessage) -> str | None:
    """The sender's address, or None when Gmail couldn't verify it."""
    addresses = getaddresses(msg.get_all("From") or [])
    if len(addresses) != 1:
        return None
    address = addresses[0][1].lower()
    if not re.fullmatch(r"[^\s@<>,;\"]+@[a-z0-9.\-]+\.[a-z0-9\-]+", address):
        return None
    return address if _is_authentic(msg, address.rsplit("@", 1)[1]) else None


def _is_authentic(msg: EmailMessage, domain: str) -> bool:
    # Only the topmost header is Gmail's own; anything below came with the message.
    results = msg.get_all("Authentication-Results") or []
    if not results:
        return False
    # Quoted strings and comments can hold text the sender chose.
    header = re.sub(r'"[^"]*"', "", str(results[0]).lower())
    while (stripped := re.sub(r"\([^()]*\)", "", header)) != header:
        header = stripped
    server, *checks = [" ".join(part.split()) for part in header.split(";")]
    if server != "mx.google.com":
        return False
    dmarc = [c for c in checks if c.startswith("dmarc=")]
    if dmarc:
        return any(c.startswith("dmarc=pass") and f"header.from={domain}" in c.split() for c in dmarc)
    return any(
        c.startswith("dkim=pass") and {f"header.i=@{domain}", f"header.d={domain}"} & set(c.split())
        for c in checks
    )


def is_automatic(msg: EmailMessage) -> bool:
    return (
        (msg.get("Auto-Submitted") or "no").strip().lower() != "no"
        or (msg.get("Precedence") or "").strip().lower() in {"bulk", "junk", "list"}
        or msg.get("List-Id") is not None
    )


def parse(msg: EmailMessage) -> SignUp | Stop | None:
    subject = " ".join(str(msg.get("Subject") or "").split())
    subject = re.sub(r"^((re|fwd?)\s*:\s*)+", "", subject, flags=re.I)
    if subject.lower().strip(" .!") in STOP_WORDS or _first_line(msg) in STOP_WORDS:
        return Stop()

    parts = [p.strip() for p in subject.split("|")]
    if len(parts) != 3 or parts[0].lower() != SIGN_UP_PREFIX:
        return None
    city = next((id_ for id_, name in CITIES.items() if name == parts[1]), None)
    street = streets.clean(parts[2])
    if city is None or not streets.name_words(street):
        return None
    return SignUp(city, street)


def _first_line(msg: EmailMessage) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
    except (KeyError, LookupError, ValueError, AttributeError):
        return ""
    if part is not None and part.get_content_type() == "text/html":
        text = re.sub(r"<(style|script).*?</\1>", "", text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", "\n", text)
    for line in text.splitlines():
        if line.strip():
            return line.strip().strip(" .!").lower()
    return ""


def apply(request: SignUp | Stop, address: str, subscribers: dict) -> tuple[str, str]:
    """Updates `subscribers` and returns the (subject, body) to reply with."""
    if isinstance(request, Stop):
        subscribers.pop(address, None)
        return (
            "[GWP] გამოწერა გაუქმდა",
            "შეტყობინებებს აღარ მიიღებთ. თქვენი მისამართი წაიშალა.\n\n"
            "You won't get any more alerts. Your address has been deleted.",
        )

    wanted = {"city": request.city, "street": request.street}
    current = subscribers.setdefault(address, [])
    if wanted not in current:
        if len(current) >= MAX_STREETS:
            return (
                "[GWP] ქუჩა ვერ დაემატა",
                f"ერთ მისამართზე მაქსიმუმ {MAX_STREETS} ქუჩის დამატებაა შესაძლებელი.\n\n"
                f"One address can follow at most {MAX_STREETS} streets.",
            )
        current.append(wanted)
    listed = "\n".join(f"  • {s['street']}, {CITIES[s['city']]}" for s in current)
    return (
        f"[GWP] გამოწერა დადასტურდა: {request.street}",
        "შეტყობინებას მიიღებთ, როცა GWP წყლის გათიშვას გამოაცხადებს ამ ქუჩებზე:\n"
        f"{listed}\n\n"
        "You'll get an email when GWP announces a water outage on these streets.",
    )
