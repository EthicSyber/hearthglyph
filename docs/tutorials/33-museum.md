# 33. Somebody is up

**You'll build** a night watch for a small museum. Its alarm panel writes down who turns the alarm on and off, which cabinet is opened,
and who signs in to its web page. The program lets a night go by, stops the clock when a rule goes off, says what to do about it, and
gathers what belongs together in a case. Along the way, you use:
- rules of your own (`parse_rules`), about one event and about two in a row, beside hearthglyph's (`load_rules`);
- `try_rules`, to try them on an ordinary week before they can wake anybody;
- `Watcher`, which tries rules on events as they come, and keeps what they find as alerts;
- `risk_scores`, to see who stands out, and `add_normal`, for what was all right;
- `respond`, with advice of your own in a small file, and `Cases`, for what you'll have to tell people in the morning.

The finished program is [`examples/t33_museum.py`](../../examples/t33_museum.py).

```sh
python examples/t33_museum.py                      # a night that's made up
python examples/t33_museum.py --try                # the rules, tried on an ordinary week first
python examples/t33_museum.py --write ~/museum     # its logs and rules, to use with hearthglyph detect
```

![A cabinet opened by the guard, which was all right, then a guessed password, the alarm turned off over the web and another cabinet opened, put in a case](../images/museum.gif)

It proposes, and you decide. It never does anything about an alert by itself.

## What the panel writes

The logs are made up, so you can break them. Each line is JSON:

```json
{"time": "2026-12-29T22:00:00+00:00", "host": "panel", "program": "alarm", "what": "cabinet-opened", "message": "cabinet 4 opened by olek", "user": "olek", "cabinet": 4, "alarm": "on"}
```

`time`, `host`, `what`, `user` and `address` are names that hearthglyph knows in any log. `cabinet` and `alarm` are this panel's own, and rules can
ask for them too. If your device writes in a way of its own, [tutorial 32](32-library.md) gives it a format first.

## A first rule

The cabinets are opened by day, when the alarm is off. So one that's opened with the alarm on is worth knowing about:

```yaml
title: A cabinet opened with the alarm on
description: The cabinets are opened by day, when the alarm is off.
logsource:
  product: hearthglyph
detection:
  opened:
    what: cabinet-opened
    alarm: 'on'
  condition: opened
level: high
```

It's a [Sigma](https://sigmahq.io) rule, the form most published ones are in. `product: hearthglyph` means any log that hearthglyph reads. Under `detection`, `opened` is a
name you choose for a few things that all have to be so, and `condition` says which names have to fit.

The quotes around `'on'` are a good habit. In YAML, `on` without them means *true* to some programs and the word to others.

## Try it on an ordinary week

Every rule seems right until you run it. `try_rules` says what it would have done:

```python
events = read_logs([week]).events
for x in try_rules(parse_rules(text)[0], events).tried:
    print(x.rule.title, x.said, x.warnings)
```

```text
the draft: A cabinet opened with the alarm on
    It goes off 7 times in 6 d 13 h, for 7 of 28 events of its kind: 1 alert, as the same thing again within a day is one
```

Seven times in seven nights. It's Olek, the guard, who reads the damp in cabinet 4 on his round at ten. A rule that goes off every night teaches everybody to
ignore it, so that has to come out:

```yaml
  round:                        # Olek reads the damp in cabinet 4 every night
    user: olek
    cabinet: 4
  condition: opened and not round
```

Leave out as little as you can. Without `cabinet: 4` it would be silent for anything that's done with Olek's badge, and a badge can be stolen.

`hearthglyph detectedit museum.yml week.jsonl` does the same while you type. It warns you about a rule that goes off all the time, and
`ctrl+t` writes an exception for you.

## One thing, and then another

The panel can also be turned off from its web page. Nobody does, but the installer could, and a cabinet that's opened soon after isn't a coincidence. Neither
event says that by itself. A correlation does:

```yaml
title: Alarm turned off over the web, then a cabinet opened
correlation:
  type: temporal_ordered
  rules: [off_by_web, opened]
  group-by: [host]
  timespan: 30m
level: critical
```

`off_by_web` and `opened` are the `name`s of two small rules in the same file, one for each event. They only count for this one, and raise nothing themselves. That's how a
cabinet can be opened every morning at twenty past eight without a word. It was the door that turned the alarm off then.

There's nothing in the file about passwords. hearthglyph has rules for those, and they work on any log that says `sign-in-failed` and `sign-in`:

```python
rules = [*load_rules(["own"]).rules, *parse_rules(RULES)[0]]
```

## Watching

A `Watcher` goes through what's new in a store each time you call `step`:

```python
self.store.add([e])
new, _ = self.watcher.step()                    # the alerts that weren't there before
```

It remembers how far it got, in the store itself. Stop the program, start it again, and no alert is missed or there twice. The same thing again is the same alert
with a higher `count`: 38 wrong passwords are one line on the screen.

`hearthglyph logs --collect` does exactly this, with your own computers' logs.

## The night

Run it, and press `space` to go on each time the clock stops.

**22:04.** Olek opens cabinet 5, with the alarm on. You ring him: that one was damp too. So it's normal, and `n` says so:

```python
where = narrowed("", [("user", e.user), ("cabinet", e.more.get("cabinet"))])      # user = olek and cabinet = 5
self.store.add_normal(alert, where, because="asked, and it was all right")
```

It's as narrow as the exception in the rule, and for the same reason. Unlike that one, it's in the store, with when and why, and `hearthglyph detect --not-normal` takes it back.

**00:40.** Somebody tries passwords for `installer`, from far away. At 00:47 one is right. Several rules say so, each from its own side, and `risk_scores` adds them up:

```text
Stands out: installer 245, 203.0.113.50 245, panel 245
```

**01:12.** The alarm is turned off over the web. Nothing is raised yet.

**01:21.** Cabinet 7 is opened. The log doesn't say by whom, and the alarm was off, so the first rule has nothing to say. The second one does.

## What to do about it

At half past one nobody thinks clearly. So decide now, and write it down:

```yaml
title: A cabinet was opened
for: [A cabinet opened with the alarm on, "Alarm turned off over the web, then a cabinet opened"]
check:
  - Ring the guard, and ask where they are
  - text: See what else the panel wrote down
    look: {host: panel}
do:
  - Don't go in alone. If nobody of yours is there, ring the police
  - Keep the cameras' recordings of tonight
```

`respond` finds what fits an alert, in this file and among hearthglyph's own advice, and fills in the names:

```python
got = respond(alert, self.store.alert_events(alert.number), self.what_to_do)
for step in got.check: ...                      # step.text, and step.commands by system if there are any
```

hearthglyph's own steps come with commands. Show them or copy them, but don't run them from a program. Part of what's in an alert was typed by whoever set it off.

## A case for the morning

`c` puts an alert in a case. What's in a case is a copy, so it's still there when the store has dropped its oldest events:

```python
self.case = self.cases.new("The night of the 29th", alerts=[alert]).number
self.cases.note(self.case, text)
save_case(self.cases.get(self.case), Path("museum-case.html"))
```

`s` asks for a note and saves a page with everything in order of time. Write the note for somebody who wasn't there.

And the cause? It's in the alerts about sign-ins: the panel's web page can be reached from anywhere, and its installer had a password that 38 guesses were enough for.
[Tutorial 31](31-bakery.md) closes the first, and a better password the second.

## The same, without a program

```sh
python examples/t33_museum.py --write ~/museum
cd ~/museum
hearthglyph detect --rules museum.yml --rules own tonight.jsonl
hearthglyph detectedit museum.yml week.jsonl
```

And for your own computers:

```sh
hearthglyph detect --keep-rule museum.yml                     # your rules are used from now on
hearthglyph detect --responses                                # says where a file such as what-to-do.yml goes
hearthglyph detect --notify                                   # how to be told of new alerts
hearthglyph logs --collect --receive --at-start               # gather and watch, whenever you're signed in
hearthglyph detect --alerts
```

## Testing it

The night that matters comes once, and you won't be looking at the code then. So test both kinds: the night it should see, and the week it should sleep through.

```python
def test_an_ordinary_week_is_quiet(tmp_path):
    museum.write(tmp_path)
    got = detect_logs([tmp_path / "week.jsonl"], read_rules([tmp_path / "museum.yml"]))
    assert got.read == 28 and got.found == []


def test_the_night(tmp_path):
    museum.write(tmp_path)
    got = detect_logs([tmp_path / "tonight.jsonl"], read_rules([tmp_path / "museum.yml"]))
    assert [f.rule.level for f in got.found] == ["critical", "high"]
```

`got.read == 28` matters. A rule also finds nothing in a file that's empty. `hearthglyph new my-rules --template detect` starts a project with tests like these.

## Ideas to try

- Write a rule for the alarm that's still off at seven in the evening. Something that *didn't* happen is harder: look at `lt` in a correlation's condition.
- Have `n` ask for the reason, and keep it with `because`. In a year, nobody will know why cabinet 5 is left out.
- Raise the level when what's in the cabinet is worth more: two rules, or one with a list of cabinets?
- Put the addresses that tried in a list with `add_bad_list`, and watch what else they do.
