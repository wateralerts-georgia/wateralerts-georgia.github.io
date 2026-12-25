"""Gmail access: reads unread messages and sends alerts."""

import email
import email.policy
import imaplib
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

MAX_MESSAGES = 200
MAX_MESSAGE_BYTES = 200_000

FOOTER = (
    "\n\n—\n"
    "გასაუქმებლად უპასუხეთ ამ წერილს სიტყვით: stop\n"
    "To stop these emails, reply with: stop\n"
    "არაოფიციალური სერვისი, არ არის დაკავშირებული GWP-სთან. / "
    "Unofficial service, not affiliated with GWP."
)


class DailyLimitReached(Exception):
    pass


class Inbox:
    def __init__(self, address: str, password: str):
        self.imap = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
        self.imap.login(address, password)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.imap.logout()

    def _folders(self) -> list[str]:
        """The inbox plus spam, whose name depends on the account's language."""
        folders = ["INBOX"]
        for line in self.imap.list()[1]:
            match = re.fullmatch(rb'\(([^)]*)\) "[^"]*" (.+)', line or b"")
            if match and rb"\Junk" in match[1].split():
                folders.append(match[2].decode("ascii"))
        return folders

    def unread(self) -> list[tuple[str, bytes, EmailMessage]]:
        found = []
        for folder in self._folders():
            self.imap.select(folder)
            uids = self.imap.uid("search", None, "UNSEEN")[1][0].split()
            for uid in uids[: MAX_MESSAGES - len(found)]:
                size = re.search(rb"RFC822\.SIZE (\d+)", self.imap.uid("fetch", uid, "(RFC822.SIZE)")[1][0])
                small = size and int(size[1]) <= MAX_MESSAGE_BYTES
                section = "(BODY.PEEK[])" if small else "(BODY.PEEK[HEADER])"
                raw = self.imap.uid("fetch", uid, section)[1][0][1]
                found.append((folder, uid, email.message_from_bytes(raw, policy=email.policy.default)))
        return found

    def mark_read(self, messages: list[tuple[str, bytes, EmailMessage]]) -> None:
        for folder in {m[0] for m in messages}:
            self.imap.select(folder)
            uids = b",".join(uid for f, uid, _ in messages if f == folder)
            self.imap.uid("store", uids, "+FLAGS", r"(\Seen)")


class Outbox:
    def __init__(self, address: str, password: str):
        self.address = address
        self.password = password
        self.smtp = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.smtp:
            self.smtp.close()

    def connect(self) -> None:
        self.smtp = smtplib.SMTP("smtp.gmail.com", 587, timeout=30)
        self.smtp.starttls()
        self.smtp.login(self.address, self.password)

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = formataddr(("GWP alerts (unofficial)", self.address))
        msg["To"] = to
        msg["Subject"] = subject
        msg["Auto-Submitted"] = "auto-generated"
        msg["List-Unsubscribe"] = f"<mailto:{self.address}?subject=stop>"
        msg.set_content(body + FOOTER)
        if not self.smtp:
            self.connect()
        try:
            try:
                self.smtp.send_message(msg)
            except smtplib.SMTPServerDisconnected:
                self.connect()
                self.smtp.send_message(msg)
        except (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused) as e:
            if b"5.4.5" in _server_text(e):
                raise DailyLimitReached from None
            raise


def _server_text(error: Exception) -> bytes:
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return b" ".join(text for _, text in error.recipients.values())
    text = error.smtp_error
    return text if isinstance(text, bytes) else str(text).encode()
