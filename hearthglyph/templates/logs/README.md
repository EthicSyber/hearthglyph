# __TITLE__

A log format of your own for `hearthglyph logs`. Made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

[oven.logformat](oven.logformat) says how the lines of a log are written, and has lines to try it on. [oven.txt](oven.txt) is a log like that.

```sh
pip install -r requirements.txt
hearthglyph formatedit oven.logformat oven.txt                    # write it, tried as you type
hearthglyph logs --log-format oven.logformat --tries              # try its lines
hearthglyph logs --log-format oven.logformat oven.txt             # read a log with it
pytest                                                            # the same, as tests
```

For a log of your own, let it work out a start: `hearthglyph formatedit mine.logformat /path/to/your.log`. In the editor, `ctrl+t` adds the next
line that doesn't fit, and `ctrl+l` works out a pattern from a line you paste.

When it's right, keep it, and the logs it's for are read with it from then on, by the collector and the forwarder too:

```sh
hearthglyph logs --keep-format oven.logformat
hearthglyph logs oven.txt --filter "heat > 240"
hearthglyph logs --collect oven.txt
```

The lines to try are in the file, so if you share it, use made-up ones, or read them first.

What a format can say is at the top of `hearthglyph.bench.logformat` (`python -m pydoc hearthglyph.bench.logformat`).
