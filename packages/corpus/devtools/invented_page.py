"""Builds pages with the structure of RBI's, for tests. Every word is invented."""

from collections.abc import Sequence

MENU = '<ul><li><a href="#">Home</a></li></ul><script>var hidden = "script";</script>'
CONTENTS = (
    "<table class='tablebg'><tr><td align='center' class='head'>Table of Contents</td></tr>"
    "<tr><td><a href='#C1' class='links'>Chapter I - Books</a></td></tr>"
    "<tr><td><a href='#C1A' class='links'>A. Lending</a></td></tr></table>"
)
START = (
    "<p>LIB/1<br>\r\nREC.No.1</p><p align='right'>June 1, 2025</p>"
    f"{CONTENTS}<p align='center' class='head'>Introduction</p><p>Books are lent.</p>"
    "<p class='head' align='center'><a id='C1'></a>Chapter I \N{EN DASH} Books</p>"
    "<p><a id='C1A'></a>A. Lending</p>"
)
END = "<p>(A Reader)<br>Chief General Manager</p>"


def p(*texts: str) -> str:
    """One <p> for each text, which can contain HTML."""
    return "".join(f"<p>{text}</p>\r\n" for text in texts)


def head(text: str) -> str:
    """A heading in bold type."""
    return f"<p class='head'>{text}</p>"


def marker(number: int) -> str:
    """The marker of a footnote, as RBI writes it."""
    return f'<sup title="The whole note"><a href="#F{number}" class="links">{number}</a></sup>'


def note(number: int, text: str) -> str:
    """A footnote."""
    return f"<p class='footnote'><a id='F{number}'></a><sup>{number}</sup> {text}</p>"


def table(*rows: Sequence[str], centred: bool = True) -> str:
    """A table, whose first row is centred."""
    lines = []
    for at, row in enumerate(rows):
        align = " align='center'" if centred and at == 0 else ""
        lines.append("<tr>" + "".join(f"<td{align}>{cell}</td>" for cell in row) + "</tr>")
    return f"<table class='tablebg'>{''.join(lines)}</table>"


def page(body: str, *, start: str = START, end: str = END, notes: str = "") -> bytes:
    """A whole page, with its menu and archive around the Direction."""
    return (
        f"<html><head><title>Library</title></head><body>{MENU}<div id='annual'>"
        "<table class='tablebg'><tr><td class='tableheader'><b>The title row</b></td></tr>"
        "<tr class='tablecontent2'><td><table width='100%' class='td'><tr><td>"
        f"{start}{body}{end}{'<hr>' if notes else ''}{notes}"
        "</td></tr></table></td></tr></table></div><div>Archives 2024</div></body></html>"
    ).encode()


def direction(entity: str, topic: str, year: str, body: str, *, notes: str = "") -> bytes:
    """A page that the store accepts as this Direction."""
    title = f"Reserve Bank of India ({entity} - {topic}) Directions, {year}"
    return page(body, start=f"<p>{title}</p>{START}", notes=notes)
