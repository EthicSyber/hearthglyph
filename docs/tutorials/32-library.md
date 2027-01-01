# 32. What happened last night

**You'll build** a morning report for a small library. It has a door that takes cards, a catalogue on the web, and the
server the catalogue runs on. Each writes a log in its own way. The program reads all three into the same fields, asks them the
questions you'd ask every morning, and follows an answer from one log into the others. Along the way, you use:
- a log format of your own (`parse_format`), for the door, whose log nothing else can read;
- `LogStore`, which keeps events from every log in one place, each once;
- filters and `count_by`, to ask who and how often, and `over_time`, to see when;
- `narrowed`, to find everything else that one address did;
- a question that needs two logs at once, which no filter can ask.

The finished program is [`examples/t32_library.py`](../../examples/t32_library.py).

```sh
python examples/t32_library.py                      # last night, made up
python examples/t32_library.py --write ~/library    # its logs and the door's format, to use with hearthglyph logs
python examples/t32_library.py ~/library            # logs of your own: files, or folders of them
```

![Who couldn't sign in, whose card was refused, then a sign-in in the middle of the night followed into the catalogue's log](../images/library.gif)

It only reads. Your logs stay as they are.

## Three logs, three ways to write one

The night is made up, so you can break it. This is a line from each log:

```text
2026-12-29 08:41:10 | card 1043 | let in
2026-12-30T02:31:17 server sshd[897]: Accepted password for returns from 203.0.113.50 port 41194 ssh2
203.0.113.50 - - [30/Dec/2026:02:34:55 +0000] "GET /admin/members.csv HTTP/1.1" 200 184220 "-" "-"
```

hearthglyph knows the last two already. Whatever the log, an event has a `time`, a `level`, `what` happened, and a `host`,
`user` and `address` if the log says. So `what = sign-in` finds a sign-in whether Linux, a Mac or Windows wrote it down.

The door is another matter. Its maker thought up the format, and nobody has heard of it.

## A format for the door

A format is a small text file. A line of the log goes in it, with a name in braces for each part that changes:

```text
format library-door
for door*.log
host door
line {time:%Y-%m-%d %H:%M:%S} | card {card} | {answer}
message card {card}: {answer}
what came-in when answer = "let in"
what went-out when answer = "went out"
what card-refused when answer = refused
level warn when answer = refused

try 2026-12-29 08:41:10 | card 1043 | let in
sees what = came-in and card = 1043
try 2026-12-29 22:47:31 | card 3310 | refused
sees what = card-refused and level = warn
try -- the door was started --
sees nothing
```

`time` has a place of its own in every event. `card` and `answer` don't, so they're fields that only this log has, and you can
filter by them like any other. The `what` lines give each thing a name, so that nobody has to remember how this door
words it.

Each `try` is a line, and `sees` says how it should be read. When the door is updated and its log changes, put a new line there and
see what breaks. `hearthglyph formatedit door.logformat door.log` does the tries while you type.

## One place for all of it

```python
store = LogStore(Path(room.name) / "night.db")
store.add_logs(logs, formats=[parse_format(DOOR)])
```

The store is a single sqlite file. An event is in it once, however often you add its log, so there's no harm in adding the same files
tomorrow, longer by a day. Here it's in a temporary folder and goes when the program does. Leave the path out, and it's the store that
`hearthglyph logs --stored` shows.

## What you'd ask every morning

A question is a filter, and what to count the answers by:

```python
QUESTIONS = [
    Question("Who signed in?", "what = sign-in", ("user", "address")),
    Question("Who couldn't sign in?", "what = sign-in-failed", ("address",)),
    Question("Whose card was refused?", "what = card-refused", ("card",)),
    Question("What did the catalogue refuse?", "status >= 400", ("address", "status")),
]
```

`count_by` answers it, and gives back a `Counter`:

```python
>>> store.count_by(["address"], "what = sign-in-failed").most_common(1)
[(('203.0.113.50',), 194)]
```

`over_time` says when it was. The program asks for bars of half an hour, and draws each question's on the same line of time, so
that things that happened together are above one another:

```python
bars = store.over_time("what = sign-in-failed", step=1800).bars      # [(when it begins, how many), ...]
```

194 failed sign-ins look alarming. They aren't, much: anything with an address on the internet gets those every
night, from programs that try every door in the street. What matters is whether one of them got in, and a count of
failures can't tell you.

## A question for two logs

This one can: who signed in while nobody was in the building? The sign-ins are in the server's log, and who was in the building is
in the door's. In the store they're in one line, in order of time:

```python
inside: set[str] = set()
for e in store.events(where="what = came-in or what = went-out or what = sign-in"):
    if e.what == "sign-in":
        if not inside:
            ...                                                      # this one's an answer
        continue
    (inside.add if e.what == "came-in" else inside.discard)(str(e.more.get("card")))
```

For each, it also asks how often the same address had failed before that moment. `until` keeps to the time before:

```python
failed = store.count(narrowed("what = sign-in-failed", [("address", e.address)]), until=e.when)
```

There are three:

```text
21:20  ines     198.51.100.24   by publickey
02:31  returns  203.0.113.50    by password   after failing 194 times
03:00  backup   192.168.4.20    by publickey
```

Ines was at home, and signs in with a key. The backup runs at three every night. The one in the middle is `returns`, the account of the machine
that takes books back, and it has a password that somebody guessed.

The program doesn't say which one is bad. It puts the facts side by side, and somebody who knows the library sees it at once.

## Follow it

Now the question is what they did next, and that isn't in the server's log. But the address is in both. `narrowed` makes a filter from
a field and a value, with quotes around whatever needs them:

```python
self.did = list(store.events(where=narrowed("", [("address", "203.0.113.50")])))
```

```text
02:31:17  server   sign-in         Accepted password for returns from 203.0.113.50 port 41194 ssh2
02:33:40  website  request         GET /admin/ 200
02:34:12  website  request         GET /admin/members 200
02:34:55  website  request         GET /admin/members.csv 200
```

Four minutes from the first right guess to the list of members. That changes the morning: it's no longer a password to
change, but people to tell.

Always use `narrowed` for a value that came from a log, rather than putting the filter together yourself. A user name can be anything that a
stranger types, `x or what = sign-in` too.

## The clocks have to agree

All of this hangs on time. If the door's clock is ten minutes slow, somebody signs in before they've come in. Set every device to get
its time from the network, and look at two logs of the same moment now and then.

Time zones are the other trap. The web server writes its own (`+0000`), and the door doesn't. A time without one is taken to be this
computer's. For a log from somewhere else, say so with `zone utc` in its format, or `--zone` on the command line.

## The same, without a program

For one look, you don't need any Python:

```sh
python examples/t32_library.py --write ~/library
cd ~/library
hearthglyph logs . --log-format door.logformat --by what
hearthglyph logs . --log-format door.logformat --filter "what = sign-in-failed" --chart
hearthglyph logs . --log-format door.logformat --filter "address = 203.0.113.50 and what != sign-in-failed"
```

And for every morning from now on:

```sh
hearthglyph logs --keep-format door.logformat         # the door's log is known from now on
hearthglyph logs --collect --syslog                   # keep gathering, from this computer and other devices
hearthglyph logs --stored                             # search it: a chart, counts, and what happened around an event
```

To gather from several computers, run `hearthglyph logs --collect --receive` on one, and `hearthglyph logs --forward` on the others.
With `--at-start`, either starts by itself from then on, whenever you sign in.
[What it can do](../CAPABILITIES.md#tools) has the steps.

## Testing it

The night never changes, so neither do the answers:

```python
def test_only_one_had_failed_before():
    scene = library.main([])
    found = library.while_empty(scene.store)
    assert ["after failing 194 times" in a.words for a in found] == [False, True, False]
    scene.close()


def test_the_doors_format():
    assert all(t.right for t in try_format(parse_format(library.DOOR)))
```

Test a night when nothing happened, too. A report that's empty because all is well looks just like one that's empty because the log
couldn't be read. That's why hearthglyph counts the lines it couldn't read, and why this program stops with a message if there's nothing in
the logs at all.

## Ideas to try

- Let Ines' home be known: a list of addresses that are left out of the last question. Then write down why each is on it.
- Ask who came in and never went out. After a power cut, or somebody holding the door for somebody else, the count is wrong. How would you notice?
- Put the last question in a file each morning at seven, with `python -m` and your system's scheduler.
- Close the way in: [tutorial 31](31-bakery.md) writes firewall rules that keep the server's sign-in for the building.
