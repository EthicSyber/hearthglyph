"""Checks that need more than a line of JSON. A file like this is a program: run only ones you've read."""
from hearthglyph.bench.checks import check


@check("old-news", "A server's page from long ago", severity="low", service=["http", "https"],
       why="A page nobody looks after may be on a computer nobody looks after.",
       fix="Update the page, or turn the server off if nobody uses it.",
       tries=[{"about": "from 2009", "facts": {"service": "http"}, "answers": {"/": "Copyright 2009"}, "sees": "2009"},
              {"about": "from 2026", "facts": {"service": "http"}, "answers": {"/": "Copyright 2009-2026"}, "sees": ""},
              {"about": "it doesn't say", "facts": {"service": "http"}, "answers": {"/": "Hello"}, "sees": ""}])
def old_news(visit):
    """Reads the years on the front page."""
    page = visit.get("/")
    years = [int(word) for word in page["page"].replace("-", " ").split() if word.isdigit() and 1990 <= int(word) <= 2100] if page else []
    if years and max(years) < 2020:
        return f"The last year on its page is {max(years)}"
    return None
