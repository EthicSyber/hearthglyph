# __TITLE__

Checks of your own for `hearthglyph scan`. Made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

- [checks.json](checks.json): checks that are only data. They can ask harmless questions and nothing else.
- [harder.py](harder.py): checks written in Python, for what data can't say.

```sh
pip install -r requirements.txt
hearthglyph checkedit checks.json                                         # write them, tried on pretend devices as you type
hearthglyph scan --checks checks.json --checks harder.py --check try      # try them all, without a network
pytest                                                                    # the same, as tests
```

Each check has `tries`: pretend devices, what they answer, and what the check should say. When they come out right, do your checks on
your own network. Scan only what's yours, or what you have permission to test:

```sh
hearthglyph scan --checks checks.json --checks harder.py --check status-page,old-news
```

In `checkedit`, `f6` does a check on one real port and offers to keep its answers as a new try. Those are your device's own words, so
read them before you share the file.

What a check can say is at the top of `hearthglyph.bench.checks` (`python -m pydoc hearthglyph.bench.checks`), and what a try can say at
the top of `hearthglyph.bench.checktry`.
