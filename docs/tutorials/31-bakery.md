# 31. Firewall rules for a small shop

**You'll build** the firewall rules of a bakery, which has a till, an office Mac and a box of files, and lets its guests use
the Wi-Fi. The program writes a rule file for each computer from one description, shows who can reach what, and looks at
what was stopped last night. If something was stopped that shouldn't have been, one key lets it in, unless that would also
let in somebody who must stay out. Along the way, you use:
- `parse_rules`, to read rules that work on Windows, macOS and Linux;
- `decide`, to ask what the rules would do with a connection, without sending anything;
- tries, which are kept in the rule file and say what must be so, and `try_rules`, which does them;
- `parse_log`, `together` and `suggest`, to learn from a firewall's log.

The finished program is [`examples/t31_bakery.py`](../../examples/t31_bakery.py).

```sh
python examples/t31_bakery.py                       # who can reach what, and what was stopped
python examples/t31_bakery.py --save ~/bakery       # a rule file for each computer
python examples/t31_bakery.py --log pfirewall.log   # what was stopped, from a log of your own
```

![The bakery's table of who can reach what, a guest refused, then the oven let in](../images/bakery.gif)

It changes no firewall. Putting the rules in place is a step of its own, near the end.

## Say who needs what

Most firewall rules go wrong in the same way: somebody couldn't print, so a port was opened to everyone, and nobody
remembers why. It helps to write down the reason instead, and let the rules follow from it. Here that's what each computer
offers, and who it's for:

```python
COMPUTERS = {
    "till": Computer("192.168.1.11", "windows"),
    "office": Computer("192.168.1.12", "mac", {"screen": (5900, ("till",))}),
    "box": Computer("192.168.1.10", "linux", {"files": (445, ("till", "office")), "recipes": (8000, ("shop",)),
                                              "sign in": (22, ("office",))}),
}
OTHERS = {"oven": "192.168.1.30", "a guest": "192.168.50.23", "the internet": "203.0.113.9"}
NEVER = ("a guest", "the internet")
```

The till offers nothing, so nothing can come in to it except a ping. Guests are on a network of their own, which most
routers can do, so their addresses are different from the shop's.

## One rule file each

`rules_for` turns that into text. This is what it makes for the box:

```text
# The bakery's box
default in block log
default out allow

allow in ping from local
allow in tcp 445 from 192.168.1.11, 192.168.1.12 as "files"
allow in tcp 8000 from local as "recipes"
allow in tcp 22 from 192.168.1.12 as "sign in"

# What must be so, whatever is added
# try on 192.168.1.0/24
# try in tcp 445 from 192.168.1.11: allow
# try in tcp 445 from 192.168.50.23: block
# try in tcp 445 from 203.0.113.9: block
...
```

Whatever no rule names is blocked, and `log` writes it down. `local` is the network the computer is on. The same file
works on all three systems, so the box could become a Mac without anybody learning pf.

## What must be so

The lines that start with `# try` are the important ones. A rule says how something is done, and a try says what you
meant. The rules will change: somebody buys a printer, somebody is in a hurry. The tries stay, and they notice.

To a rule file they're only comments. `try_rules` finds them, holds each one up against the rules, and says how it comes
out on each system:

```python
def broken(name: str, text: str) -> list[Tried]:
    """What must be so, and isn't, with these rules."""
    return [t for t in try_rules(text, systems=[COMPUTERS[name].system]) if t.right is False]
```

Watch it catch the classic mistake, a rule without a `from`:

```python
>>> [t.trying.words for t in broken("box", rules_for("box", ("allow in tcp 445",)))]
['in tcp 445 from 192.168.50.23', 'in tcp 445 from 203.0.113.9']
```

Write tries for what must be blocked as well as for what must work. When something that should work doesn't, you hear about
it by lunchtime. When something that should be blocked isn't, nobody tells you.

## Who can reach what

`decide` takes a firewall's rules, a connection, and what's known about the computer, and answers as that system would. So
the table on the screen is every visitor held up against everything on offer:

```python
wall = parse_rules(rules[name]).firewall(me.system)
answer = decide(wall, Connection("in", "tcp", port, address, me.address), Here((SHOP,)))
out[who, name, what] = answer.verdict == "allow"
```

`Here((SHOP,))` says which network `local` means. Without it that depends on the computer the program runs on, and the
bakery's rules would come out differently in your kitchen.

`verdict` is `allow`, `block`, `refuse` or `depends`. The last is for what can't be known from here, such as which program
is asking. `answer.ways` holds each way it could go, with the rule that decides.

## Last night

A firewall that logs what it stops tells you two things: who has been trying, and what you forgot. `parse_log` reads the
Linux kernel's lines and Windows' `pfirewall.log`, and `together` puts the same thing over and over on one line:

```python
>>> for x in together(last_night()):
...     print(x.count, x.last.text)
28 coming in TCP from 192.168.50.23 to port 445 (smb)
14 coming in TCP from 192.168.50.23 to port 22 (ssh)
4 coming in TCP from 192.168.1.30 to port 445 (smb)
```

The first two are a guest's laptop that looks round every network it joins. The third is the oven. It saves what it baked
to the box each morning, and it was left out of the description.

`suggest` gives the line that would let one of them in, and no more than that one:

```python
>>> suggest(together(last_night())[2].last)
'allow in tcp 445 from 192.168.1.30'
```

The number of times says nothing about whether it should be let in. Here the loudest is the one to keep out.

## Let it in, if nothing breaks

This is where the tries earn their keep. The `a` key adds the line to a copy of the rules and does the tries first:

```python
line = suggest(self.stopped[self.chosen].last)
wrong = broken("box", rules_for("box", (*self.learnt, line)))
if wrong:
    self.said = f"No. This has to stay so: {wrong[0].trying.words}: {wrong[0].trying.expected}"
    return
self.learnt.append(line)
```

For the guest it says no. For the oven, a `no` in the table turns to `yes`. Whoever is at the keyboard, in whatever hurry,
can't open the box to the guests without first changing the line that says they must stay out.

When you've let something in, put it in the description too. The oven belongs in `COMPUTERS`, next to the till:
`"files": (445, ("till", "office", "oven"))`.

## Putting it in place

`--save` writes the three files, but none of them if one breaks a try, or has a rule that its system can't keep to:

```python
left_out = translate(parse_rules(text), COMPUTERS[name].system, [SHOP]).left_out
```

Copy each file to its computer. From there, hearthglyph does the rest:

```sh
hearthglyph ruleedit box.rules                                  # change it, with the tries done as you type
hearthglyph firewall box.rules --tries                          # do them once more
sudo "$(which hearthglyph)" firewall box.rules --changes        # what would be different from the rules here now
sudo "$(which hearthglyph)" firewall box.rules --apply          # try them for a minute, then type keep
sudo "$(which hearthglyph)" firewall --blocked                  # the morning after
```

On Windows there's no `sudo`: run the terminal as administrator, and start each line with `hearthglyph firewall`.
If the new rules cut you off, wait: without `keep`, everything goes back by itself.

## Testing it

The night is made up and the shop's network is given, so the answers are the same on any computer:

```python
def test_the_rules_do_what_they_must():
    for name in bakery.COMPUTERS:
        assert not bakery.broken(name, bakery.rules_for(name))


def test_a_guest_stays_out():
    scene = bakery.Bakery(bakery.last_night())
    app = App(scene, headless=(104, 30))
    app.feed("a")
    assert "No. This has to stay so" in app.step() and not scene.learnt
```

Test that your tries can fail, too. Add `allow in tcp 445` and check that `broken` says so. A test that has never failed
might not be testing anything.

## Ideas to try

- Give the guests something: the menu, on a port of its own. Which tries have to change, and which mustn't?
- Block a published list of addresses as well: `hearthglyph firewall --fetch drop`, then `bad = list "drop.txt"` and
  `block in from bad`.
- Describe your own home. `hearthglyph scan` finds what's there ([tutorial 30](30-pottery.md)), and
  `hearthglyph new my-rules --template firewall` starts you off with rules, tries and tests.
- Show the log as it happens, with `follow_log` in a worker thread.
