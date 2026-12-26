"""Reading a chat exported from WhatsApp (More → Export chat): a .txt, or a .zip
with it (D-058). WhatsApp gives apps no access to old messages, so this file is
the only way to bring them in. Pure."""

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date

MAX_TEXT = 60 * 1024 * 1024
MAX_FILES = 200  # readable files taken from one zip

# Android "12/01/24, 9:05 pm - Name: text"; iPhone "[12/01/24, 9:05:33 PM] Name: text".
_LINE = re.compile(
    r"^\u200e?\[?(?P<a>\d{1,4})[/.\-](?P<b>\d{1,2})[/.\-](?P<c>\d{2,4}),?\s+"
    r"(?P<time>\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:\s?[ap]\.?\s?m\.?)?)\]?\s*(?:-\s)?(?P<rest>.*)$",
    re.I,
)
_SENDER = re.compile(r"^\u200e?(?P<who>[^:]{1,80}): (?P<text>.*)$", re.S)
_TITLE = re.compile(r"^WhatsApp Chat (?:with|-) (?P<name>.+)$", re.I)


class NotAChat(ValueError):
    pass


@dataclass
class ChatDay:
    day: date
    lines: list[str] = field(default_factory=list)
    people: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True)
class ExportedChat:
    name: str
    days: list[ChatDay]
    messages: int
    files: dict[str, bytes]  # readable files that came in the zip


def _open(content: bytes, file_name: str, readable) -> tuple[str, str, dict[str, bytes]]:
    """(chat text, its file's name, attached files)."""
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return content.decode("utf-8-sig", "replace"), file_name, {}
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = [i for i in archive.infolist() if not i.is_dir()]
        texts = [i for i in entries if i.filename.lower().endswith(".txt")]
        chat = next(
            (i for i in texts if i.filename.lower().endswith("_chat.txt")),
            max(texts, key=lambda i: i.file_size, default=None),
        )
        if chat is None or chat.file_size > MAX_TEXT:
            raise NotAChat("The zip has no WhatsApp chat text in it.")
        files: dict[str, bytes] = {}
        budget = MAX_TEXT
        for i in entries:
            if i is chat or not readable(i.filename) or len(files) >= MAX_FILES:
                continue
            budget -= i.file_size
            if budget < 0:
                break
            files[i.filename.rsplit("/", 1)[-1]] = archive.read(i)
        text = archive.read(chat).decode("utf-8-sig", "replace")
        own_name = chat.filename.rsplit("/", 1)[-1]
        return text, file_name if own_name.lower() == "_chat.txt" else own_name, files


def _title(file_name: str) -> str:
    stem = re.sub(r"\.(txt|zip)$", "", file_name.strip(), flags=re.I)
    stem = re.sub(r"\s*\(\d+\)$", "", stem)  # "… (1)", a second download
    found = _TITLE.match(stem)
    return (found["name"] if found else stem).strip() or "WhatsApp chat"


def _order(matches: list[re.Match[str]]) -> str:
    """Phones write dates their own way: a part above 12 gives the day away.
    Unclear (every day up to the 12th) counts as day first."""
    if any(len(m["a"]) == 4 for m in matches):
        return "ymd"
    if any(int(m["a"]) > 12 for m in matches):
        return "dmy"
    return "mdy" if any(int(m["b"]) > 12 for m in matches) else "dmy"


def _date(m: re.Match[str], order: str) -> date | None:
    a, b, c = int(m["a"]), int(m["b"]), int(m["c"])
    year, month, day = {"ymd": (a, b, c), "dmy": (c, b, a), "mdy": (c, a, b)}[order]
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def parse_export(content: bytes, file_name: str, readable=lambda name: False) -> ExportedChat:
    text, chat_file, files = _open(content, file_name, readable)
    if len(text) > MAX_TEXT:
        raise NotAChat("The chat is too large.")
    lines = text.replace("\u202f", " ").replace("\u00a0", " ").splitlines()
    matches = [m for line in lines if (m := _LINE.match(line))]
    if not matches:
        raise NotAChat("This isn't a chat exported from WhatsApp. In the chat: More → Export chat.")
    order = _order(matches)
    days: dict[date, ChatDay] = {}
    current: ChatDay | None = None
    count = 0
    for line in lines:
        m = _LINE.match(line)
        day = _date(m, order) if m else None
        if m is None or day is None:  # the next line of a longer message
            if current is not None and current.lines and line.strip():
                current.lines[-1] += "\n" + line
            continue
        said = _SENDER.match(m["rest"])
        if said is None:
            continue  # WhatsApp's own notices ("… created group", encryption)
        current = days.setdefault(day, ChatDay(day))
        who = said["who"].strip("\u200e ")
        current.lines.append(f"{m['time']} {who}: {said['text']}")
        if who not in current.people:
            current.people.append(who)
        count += 1
    if not count:
        raise NotAChat("There are no messages in this chat.")
    return ExportedChat(_title(chat_file), sorted(days.values(), key=lambda d: d.day), count, files)
