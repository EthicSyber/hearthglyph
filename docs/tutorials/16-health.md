# 16. A health dashboard

**You'll build** a dashboard that watches a few sites. For each one it shows:
- whether the site is up, and its status code;
- how long it took to answer, with a little chart of recent times;
- how many days are left on its certificate;
- its uptime.

Choosing a site charts its response times below the table. The finished program is
[`examples/t16_health.py`](../../examples/t16_health.py).

```sh
python examples/t16_health.py
python examples/t16_health.py https://example.com https://api.example.com/health
```

It's small because it's assembled from pieces you've already met:
- a `Table` with formatted columns;
- a `LineChart` and `sparkline`;
- background work (`run_in_thread`, `every`);
- the HTTP and network workbenches from `hearthglyph.bench`.

## Checking without freezing

A check waits on the network, so it runs on a worker thread. The results come back to the
app's thread, where it's safe to change the table:

```python
def check(self, site):
    if site.checking:                       # still waiting on the last one: don't pile up
        return
    site.checking = True

    def work():                             # runs on a worker thread
        return check_site(site.url, self.sender), self.certs(site.url)

    def done(out):                          # back on the app's thread
        (status, ms, error), days = out
        site.checking, site.status, site.error, site.cert_days = False, status, error, days
        ...
        self.table.set_rows(self.sites)     # the selection stays on the same site

    self.app.run_in_thread(work, on_done=done)
```

`on_enter` checks every site once, then `self.app.every(self.every, self.check_all)` repeats
it. Certificates change rarely, so they're read once a minute, not every round.

## Sending the requests

`hearthglyph.bench.http` sends a request and times each part of it: the name lookup, the
connection, TLS, waiting for the first byte, and the download. A failure is an `HttpError` with
a plain reason:

```python
from hearthglyph.bench.http import HttpError, Request, send

try:
    r = send(Request("GET", url, timeout=10))
    status, ms = r.status, r.timing["total"]
except HttpError as e:
    status, error = None, e.message          # "couldn't find example.test: ..."
```

The certificate's days left come from `hearthglyph.bench.netcheck.certificate(host).days_left`.
It reads certificates that aren't trusted, too, and says why they aren't.

## Showing state at a glance

Columns can show anything about a row: here each row is a `Site` object, and a column's `fmt`
turns a value into text (markup allowed). The first column is a coloured dot:

```python
Column("state", "", width=6, fmt=lambda s: {"up": "[#7ccf6b]● up[/]", ...}[s])
Column("ms", "Recent", width=22, fmt=lambda m: sparkline(m[-22:]))
```

`state` is a property on `Site`:
- **down:** an error, or a 5xx status;
- **warn:** a 4xx status, or a certificate with under two weeks left;
- **up:** anything else.

Keeping that logic out of the drawing code makes it easy to test.

## Testing it without the internet

The scene takes the function that sends requests and the one that reads certificates as
arguments, so a test can pass fakes:

```python
def fake_send(req):
    if "down" in req.url:
        raise HttpError("couldn't connect to down.test:443: Connection refused")
    return Response(503 if "sick" in req.url else 200, "OK", [], b"", req.url, timing={"total": 40.0})

app = App(Health(["https://ok.test", "https://sick.test", "https://down.test"], sender=fake_send,
                 certs=lambda url: 10), headless=(100, 24))
assert app.wait_until(lambda: all(s.checks for s in app.scene.sites), 5)
```

`wait_until` keeps stepping the app in real time until the worker threads have reported back.
See `test_t16_health` in [`tests/test_examples.py`](../../tests/test_examples.py).

## Where to go from here

- Use `hearthglyph http` to write and try the requests you'll watch, and keep them in a
  `.http` file.
- Use `hearthglyph url --network` for a closer look at one site's certificate and redirects.
- Save the list of sites with `Store` ([tutorial 12](12-saving.md)), or remember the table's
  sort with `Layouts`.
