# 30. A health check for your network

**You'll build** a weekly round for a small pottery, which has a router, a box of files and a kiln that's on the network. The
program finds what's open, looks for trouble, and makes one list of jobs from all of it, with the most pressing first and
what's new since last week marked. Along the way, you use:
- `discover` and `scan_ports`, to find devices and what's open on them;
- `load_weaknesses`, to look up what's published about the versions found;
- a check of your own, written as data, and `Checker`, which does it along with the ones that come with hearthglyph;
- `compare`, `save_scan` and `load_scan`, to say what's new;
- a pretend network, to try all of it on.

The finished program is [`examples/t30_pottery.py`](../../examples/t30_pottery.py).

```sh
python examples/t30_pottery.py                          # a pretend pottery
python examples/t30_pottery.py --save ~/pottery.json    # the same as a file, and kiln.json beside it
python examples/t30_pottery.py --live                   # your own network
```

![The pottery's jobs for the week, and what to do about each](../images/pottery.gif)

Only scan networks that are yours, or that you've been asked to look after. This one refuses any address that isn't private.

## Four questions

A look round is four questions, each answered by a call or two:

```python
def look_round(scan: Scan, ports: str = PORTS, dialler=None, ask=identify, visit=Visit) -> Scan:
    devices = scan_ports([h.address for h in scan.found], ports, dialler=dialler, identify=ask)
    published, checks = load_weaknesses(), our_checks()
    for device in devices.values():
        published.check(device.open)
    Checker(devices.values(), checks, visit=visit).run()
    scan.add_ports(devices, ports)
    scan.checks = [c.name for c in checks]
    return scan
```

- **What's there?** `scan` comes from `discover()`, which finds the devices.
- **What's open, and what is it?** `scan_ports` connects to each port, and `identify` asks the open ones what they are.
- **Is that version known to be weak?** `check` looks each one up in the list of published weaknesses, and puts what it finds
  in the port's `weak`. Nothing is sent to the device for this.
- **Is anything set up badly?** `Checker` does small, harmless checks, and puts what they see in the port's `checks`.

The three arguments at the end are who gets asked. Left alone, they're the real network. That's what makes the pretend
pottery possible, further down.

## A check of your own

hearthglyph's checks know about databases and certificates. They don't know about kilns. This one's page, `/status`, says how
hot it is and has a box for changing that, and it should ask for a password first. A check says what to ask, what to look
for, and what to say:

```python
KILN = {
    "name": "kiln-open",
    "title": "Anyone can work the kiln",
    "severity": "high",
    "service": "http",
    "asks": [{"name": "page", "get": "/status"}],
    "finds": [{"from": "page", "match": "Kiln at (\\d+) °C.*Set target",
               "say": "It's at $1 °C, and its page would change that for anyone"}],
    "why": "Anyone on the network could set it to 1300 °C, or turn it off with a week's work inside.",
    "fix": "Set a password on the kiln's own page, under Settings. ...",
    "tries": [...],
}
```

It only reads the page. A check written as data can't do more than that: it can ask for a plain page or say a few harmless
lines, and anything else is refused when it's read. The point is to learn that the door is open, not to walk in.

`tries` are pretend devices, with what the check should say of each:

```python
"tries": [
    {"about": "no password", "facts": {"service": "http"},
     "answers": {"/status": "Kiln at 1240 °C. Set target: 1260"}, "sees": "at 1240 °C"},
    {"about": "it asks for one", "facts": {"service": "http"},
     "answers": {"/status": "HTTP/1.1 401 Unauthorized\n\nSign in"}, "sees": ""},
],
```

The second matters as much as the first: a check that cries wolf is soon ignored. `try_all` does them:

```python
>>> for check, attempt in try_all(read_checks(json.dumps({"checks": [KILN]}))):
...     print(attempt.right, attempt.text)
True high: It's at 1240 °C, and its page would change that for anyone
True it sees nothing
```

`--save` writes this check to `kiln.json`, so you can open it in the editor, which does the tries again as you type:

```sh
hearthglyph checkedit ~/kiln.json
```

`our_checks` puts it with the others. It leaves out those marked `guest`, which sign in the way strangers are invited to:

```python
def our_checks() -> list:
    return [c for c in load_checks() if not c.guest] + read_checks(json.dumps({"checks": [KILN]}))
```

## One list of jobs

By now there are findings on some ports, published weaknesses on others, and new devices. Whoever looks after the pottery
wants to know what to do first. So everything becomes a `Job`, with a level, a place, and what to do about it:

```python
for f in r.checks or ():
    out.append(Job(f.severity, where, f"{f.title}. {f.text}", f.why, f.fix, fresh or ...))
for report in r.weak or ():
    if report.found:
        worst = max((w.score or 0 for w in report.likely), default=0)
        level = "high" if any(w.exploited for w in report.likely) else "medium" if worst >= 7 else "low"
        out.append(Job(level, where, f"{report.product.text}: {report.text}", ..., report.advice, fresh or ...))
```

A finding has seen something for certain. A weakness has only read a version number, which might be wrong, or might have
been fixed without changing. So a serious one is a *medium* job, unless attackers are known to use it. That's a choice, and
it's one line, so make your own.

An empty list doesn't mean that all's well. It means that nothing was found by looking at a few ports, politely.

## What's new

The same kiln tops the list every week until somebody sets its password. A new device or a newly opened port is different:
something changed. `compare` takes two scans and says what:

```python
changes = compare(before, scan).new if before is not None else []
new = {(c.address, c.port, c.kind) for c in changes}
```

Each change has an address, a port (0 when it's about the whole device) and a kind: `device`, `port`, `program`,
`weakness` or `check`. Jobs that match one are marked, and come first among those of their level.

The scan before is a file. `save_scan` writes one and `load_scan` reads it, so a weekly round on your own network is one line:

```sh
python examples/t30_pottery.py --live --since ~/home.json --save ~/home.json
```

The first time there's no file yet, so leave `--since` out.

## A pretend pottery

You can't ask a real kiln to forget its password so that you can test your program. The pretend pottery is a dictionary of
devices, and what's on each of their ports:

```python
THIS_WEEK = {
    **LAST_WEEK,
    ("192.168.1.9", "shelf"): {**SHELF, 6379: Service("redis")},                      # somebody has been trying things out
    ("192.168.1.23", ""): {23: Service("telnet", said="login:")},                     # and what's this?
}
ANSWERS = {("192.168.1.8", 80): KILN["tries"][0]["answers"], ("192.168.1.9", 6379): {"PING": "+PONG"}}
```

Three small stand-ins put it behind the real code:

- `PretendDialler` is what the port scan asks through. A port is open if it's in the dictionary, and refused if not.
- `ask` looks a service up in the dictionary, where `identify` would have connected to it.
- `PretendVisit` answers the checks from `ANSWERS`. It comes with hearthglyph, and the check editor uses it too.

Everything else, from the pace of the scan to the order of the jobs, is what runs on your own network.

## The screen

Looking round takes a while, so the scene does it on another thread and draws what it has in the meantime:

```python
def go(self) -> None:
    if not self.busy:
        self.busy, self.problem = True, ""
        self.app.run_in_thread(self.look, on_done=self.done, on_error=self.failed)
```

`done` is called back on the app's own thread, so it can change the list without any locks.

## The same, without a program

For your own home, hearthglyph does most of this by itself:

```sh
hearthglyph scan                                                                     # the screen
hearthglyph scan --ports common --check all --checks ~/kiln.json --save ~/home.json  # everything, with your own check
hearthglyph scan --ports common --check all --since ~/home.json --save ~/report.html # what's new, as a report
```

Write a program when you want something it doesn't do: your own idea of what's urgent, a message to your phone, or a
round of three workshops at once.

## Testing it

The pretend pottery never changes, so a test can say exactly what the list should be:

```python
def test_the_round():
    scan = pottery.pottery()
    before = pottery.pottery(pottery.LAST_WEEK, pottery.MONDAY - 7 * 86400)
    todo = pottery.jobs(scan, before)
    assert (todo[0].where, todo[0].level, todo[0].new) == ("shelf port 6379", "high", True)
    assert (todo[1].where, todo[1].new) == ("kiln port 80", False)
```

Don't test how many weaknesses a version has. The list is made again every week, and the number grows.

## Ideas to try

- Add a key that marks a job as fine as it is, with a reason, and keep those in a `Store` ([tutorial 12](12-saving.md)).
- Run it from a timer, and only say something when a job is new.
- Write a check for something you own. `hearthglyph new ~/my-checks --template check` starts you off with two and their tests.
- Listen as well as look: [tutorial 29](29-greenhouse.md) watches what the devices say to each other.
