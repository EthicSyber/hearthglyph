# __TITLE__

Detection rules of your own for `hearthglyph detect`. Made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

[oven.yml](oven.yml) says what to look for: one rule about a single event, and one about several together. They're [Sigma](https://sigmahq.io) rules, a form that other programs
read too. [oven.jsonl](oven.jsonl) is a log they find something in, and [quiet.jsonl](quiet.jsonl) one in which they should find nothing.

```sh
pip install -r requirements.txt
hearthglyph detectedit oven.yml oven.jsonl                          # write them, tried as you type
hearthglyph detect --rules oven.yml oven.jsonl                      # what they find, and why
hearthglyph detect --rules oven.yml quiet.jsonl
pytest                                                            # the same, as tests
```

For a rule about your own computers, `hearthglyph detectedit mine.yml` tries it on what `hearthglyph logs --collect` has gathered, or on this computer's own log. It says how often the rule
would go off, and warns you if that's all the time: `ctrl+t` then adds an exception for what's usual. In `hearthglyph logs`, `w` on an event writes a rule that finds it.

When a rule is right, keep it. It's used from then on, by a collector that's running too:

```sh
hearthglyph detect --keep-rule oven.yml
hearthglyph detect --kept-rules
hearthglyph detect --forget-rule oven.yml
```

What a rule can say is at the top of `hearthglyph.bench.sigma` (`python -m pydoc hearthglyph.bench.sigma`).
