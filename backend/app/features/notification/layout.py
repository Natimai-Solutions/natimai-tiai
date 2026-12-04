"""The formatted twin of a mail: its plain text, laid out as HTML.

Every mail of this console is written once, as plain text, by the module that
knows what it says. This module only *dresses* that text: the HTML part is
derived from it line by line, so the two alternatives of a message cannot say
different things, and a mail added tomorrow is formatted without a template of
its own.

What a mail's text may contain, and what it becomes:

* a first paragraph — the lead, set larger: what happened, in a sentence;
* a line in capitals after a blank line (« ÉTAT COURANT ») — a section title;
* indented lines — the section's rows; « label : value » has its value in bold;
* ``•`` lines — a list, nested by their indentation; a line aligned under a
  bullet's text continues it;
* a line starting with ``…`` — « and N more », muted;
* « label : https://… » — a link named by its label; the last one of the mail
  is its button, because a mail asks for one thing;
* a last paragraph — why the reader receives the mail, small and muted.

The ``Tone`` is the cadence the mail belongs to: it only picks the colour of
the band and of the button, so that an alert does not look like the morning's
digest in an inbox preview.

Everything the text carries is escaped: a hostname, a threat name or typed
instructions are data, never markup.
"""

import enum
import html
import re
from dataclasses import dataclass

from app.core.config import settings


class Tone(enum.StrEnum):
    """Which kind of mail this is, for the eye."""

    # Sent the moment something happened: a threat, a failing disk.
    URGENT = "urgent"
    # Addressed to one person about something they must do or set up.
    ACTION = "action"
    # The morning's digest.
    DAILY = "daily"
    # The week's review.
    WEEKLY = "weekly"
    # About the account itself, or the console's own plumbing.
    ACCOUNT = "account"


# Band and button, per tone. Dark enough for white text at WCAG AA.
_ACCENT: dict[Tone, str] = {
    Tone.URGENT: "#b42318",
    Tone.ACTION: "#175cd3",
    Tone.DAILY: "#0e7090",
    Tone.WEEKLY: "#4338ca",
    Tone.ACCOUNT: "#344054",
}

_INK = "#101828"
_MUTED = "#667085"
_RULE = "#eaecf0"
_PAGE = "#f2f4f7"
_FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

_URL = re.compile(r"https?://[^\s<>\"']+")
# « Ouvrir la console : https://… » — a label, a colon (French puts a space
# before it), a URL to the end of the line.
_ACTION = re.compile(r"^(?P<label>[^:]*[^:\s])\s?:\s(?P<url>https?://\S+)$")
# « Redémarrage requis : 4 poste(s) » — short label, then its value.
_PAIR = re.compile(r"^(?P<label>[^:]{2,70}?)(?P<sep>\s?:\s)(?P<value>\S.*)$")
_INDENT_PX = 14


@dataclass(frozen=True)
class _Line:
    indent: int
    text: str

    @property
    def bullet(self) -> bool:
        return self.text.startswith("• ")


def _parse(line: str) -> _Line:
    stripped = line.lstrip(" ")
    return _Line(len(line) - len(stripped), stripped.rstrip())


def _is_heading(line: _Line) -> bool:
    """Capitals only, at the margin, with at least two letters."""
    text = line.text
    letters = [c for c in text if c.isalpha()]
    return (
        line.indent == 0
        and len(letters) >= 2
        and text == text.upper()
        and not _URL.search(text)
        and not line.bullet
    )


def _inline(text: str) -> str:
    """``text`` escaped, its URLs made links."""
    out: list[str] = []
    last = 0
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(".,;)")
        out.append(html.escape(text[last : match.start()]))
        out.append(
            f'<a href="{html.escape(url, quote=True)}" '
            f'style="color:{_INK};word-break:break-all">{html.escape(url)}</a>'
        )
        last = match.start() + len(url)
    out.append(html.escape(text[last:]))
    return "".join(out)


def _row(line: _Line, continued: list[str]) -> str:
    """One indented line of a section, with what continues it."""
    pad = (line.indent // 2) * _INDENT_PX
    text = line.text
    if line.bullet:
        body = _inline(text[2:])
        for more in continued:
            body += "<br>" + _inline(more)
        return (
            f'<tr><td style="padding:3px 0 3px {pad}px;vertical-align:top;'
            f'width:14px;color:{_MUTED}">&bull;</td>'
            f'<td style="padding:3px 0">{body}</td></tr>'
        )
    if text.startswith("…"):
        return (
            f'<tr><td colspan="2" style="padding:3px 0 3px {pad}px;'
            f'color:{_MUTED};font-style:italic">{_inline(text)}</td></tr>'
        )
    pair = _PAIR.match(text) if line.indent else None
    if pair and not _URL.search(pair.group("label")):
        body = (
            f'<span style="color:{_MUTED}">{html.escape(pair.group("label"))}'
            f"{html.escape(pair.group('sep'))}</span>"
            f"<strong>{_inline(pair.group('value'))}</strong>"
        )
    else:
        body = _inline(text)
    for more in continued:
        body += "<br>" + _inline(more)
    return f'<tr><td colspan="2" style="padding:3px 0 3px {pad}px">{body}</td></tr>'


def _link(label: str, url: str, accent: str, *, button: bool) -> str:
    href = html.escape(url, quote=True)
    if button:
        return (
            '<table role="presentation" cellpadding="0" cellspacing="0" '
            'style="margin:16px 0 14px"><tr>'
            f'<td style="background:{accent};border-radius:6px">'
            f'<a href="{href}" style="display:inline-block;padding:11px 20px;'
            f"font-family:{_FONT};font-size:15px;font-weight:600;color:#ffffff;"
            f'text-decoration:none">{html.escape(label)}</a></td></tr></table>'
        )
    return (
        f'<p style="margin:8px 0"><a href="{href}" style="color:{accent};'
        f'font-weight:600;text-decoration:none">{html.escape(label)} &rarr;</a></p>'
    )


def _paragraphs(text: str) -> list[list[_Line]]:
    """The text cut at its blank lines."""
    out: list[list[_Line]] = []
    current: list[_Line] = []
    for raw in text.splitlines():
        if raw.strip():
            current.append(_parse(raw))
        elif current:
            out.append(current)
            current = []
    if current:
        out.append(current)
    return out


def _render_paragraph(
    lines: list[_Line], accent: str, *, lead: bool, button_at: tuple[int, int] | None
) -> str:
    """One paragraph. ``button_at`` is ``(paragraph, line)`` of the mail's
    button when it is in this paragraph, as ``(-1, line)``."""
    out: list[str] = []
    rows: list[str] = []

    def flush_rows() -> None:
        if rows:
            out.append(
                '<table role="presentation" cellpadding="0" cellspacing="0" '
                f'width="100%" style="margin:0 0 6px;font-size:15px;line-height:22px">'
                f"{''.join(rows)}</table>"
            )
            rows.clear()

    index = 0
    while index < len(lines):
        line = lines[index]
        action = _ACTION.match(line.text)
        if action:
            flush_rows()
            is_button = button_at is not None and button_at[1] == index
            out.append(
                _link(
                    action.group("label"),
                    action.group("url"),
                    accent,
                    button=is_button,
                )
            )
            index += 1
            continue
        if index == 0 and len(lines) > 1 and _is_heading(line):
            out.append(
                f'<h2 style="margin:22px 0 8px;padding-top:16px;border-top:1px solid '
                f"{_RULE};font-size:12px;line-height:16px;letter-spacing:.06em;"
                f'color:{accent};font-weight:700">{html.escape(line.text)}</h2>'
            )
            index += 1
            continue
        if line.indent or line.bullet:
            # What is aligned under a bullet's text, or deeper than a row
            # without being one itself, continues the line above.
            continued: list[str] = []
            under = line.indent + 2
            while index + 1 < len(lines):
                nxt = lines[index + 1]
                if nxt.indent < under or nxt.bullet or nxt.text.startswith("…"):
                    break
                if not line.bullet and nxt.indent == line.indent:
                    break
                if _ACTION.match(nxt.text):
                    break
                continued.append(nxt.text)
                index += 1
            rows.append(_row(line, continued))
            index += 1
            continue
        flush_rows()
        size = (
            "17px;line-height:25px;font-weight:600" if lead else "15px;line-height:22px"
        )
        out.append(
            f'<p style="margin:0 0 10px;font-size:{size}">{_inline(line.text)}</p>'
        )
        index += 1
    flush_rows()
    return "".join(out)


def _title(subject: str) -> str:
    """The subject without the console's name in front of it."""
    project = settings.PROJECT_NAME
    for dash in (" — ", " - ", " : ", ": "):
        prefix = f"{project}{dash}"
        if subject.startswith(prefix) and len(subject) > len(prefix):
            rest = subject[len(prefix) :]
            return rest[0].upper() + rest[1:]
    return subject


def html_mail(subject: str, text: str, tone: Tone = Tone.ACTION) -> str:
    """``text`` as an HTML document, titled by ``subject``, in ``tone``."""
    accent = _ACCENT[tone]
    paragraphs = _paragraphs(text)
    # « Why you receive this » closes every mail but the account's own, whose
    # last paragraph is part of what it says (a link's expiry).
    footer: list[_Line] | None = None
    if tone is not Tone.ACCOUNT and len(paragraphs) > 1:
        last = paragraphs[-1]
        if not any(_ACTION.match(line.text) for line in last):
            footer = paragraphs.pop()

    # The mail's button: its last named link.
    button_at: tuple[int, int] | None = None
    for p_index, lines in enumerate(paragraphs):
        for l_index, line in enumerate(lines):
            if _ACTION.match(line.text):
                button_at = (p_index, l_index)

    body = "".join(
        _render_paragraph(
            lines,
            accent,
            lead=p_index == 0,
            button_at=(
                (-1, button_at[1])
                if button_at is not None and button_at[0] == p_index
                else None
            ),
        )
        for p_index, lines in enumerate(paragraphs)
    )
    preview = paragraphs[0][0].text if paragraphs else ""
    footer_html = ""
    if footer:
        footer_html = (
            f'<tr><td style="padding:16px 28px 22px;border-top:1px solid {_RULE};'
            f'font-family:{_FONT};font-size:12px;line-height:18px;color:{_MUTED}">'
            f"{'<br>'.join(_inline(line.text) for line in footer)}</td></tr>"
        )
    title = html.escape(_title(subject))
    project = html.escape(settings.PROJECT_NAME)
    return (
        "<!DOCTYPE html>"
        '<html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light only">'
        f"<title>{html.escape(subject)}</title></head>"
        f'<body style="margin:0;padding:0;background:{_PAGE}">'
        # What an inbox shows after the subject: the lead, not the band's text.
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0">'
        f"{html.escape(preview)}</div>"
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
        f'style="background:{_PAGE}"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" cellpadding="0" cellspacing="0" width="600" '
        'style="width:100%;max-width:600px;background:#ffffff;border-radius:8px;'
        f'overflow:hidden;border:1px solid {_RULE}">'
        f'<tr><td style="background:{accent};padding:18px 28px;font-family:{_FONT}">'
        '<div style="font-size:12px;line-height:16px;letter-spacing:.06em;'
        f'text-transform:uppercase;color:#ffffff;opacity:.85">{project}</div>'
        '<div style="margin-top:4px;font-size:20px;line-height:26px;font-weight:700;'
        f'color:#ffffff">{title}</div></td></tr>'
        f'<tr><td style="padding:24px 28px 18px;font-family:{_FONT};color:{_INK}">'
        f"{body}</td></tr>"
        f"{footer_html}"
        "</table></td></tr></table></body></html>"
    )
