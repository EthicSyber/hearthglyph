# 28. A game for two computers

**You'll build** Ember Volley. An ember flies between two paddles, quicker each time it's hit back; miss it
and the other player scores, and five points win. Each player sits at their own computer. Along the way, you use:
- a game that's one object, moved on a frame at a time, that can be put back to an earlier frame;
- `Rollback`, which hides the time it takes for the other player's keys to arrive;
- `Link`, a quick connection between two computers, with a key to join;
- a robot at the far end of a pretend bad line, to play and test without a second computer;
- what to show at once, and what to wait to be sure of.

The finished program is [`examples/t28_volley.py`](../../examples/t28_volley.py).

```sh
python examples/t28_volley.py                    # against a robot
python examples/t28_volley.py --host             # shows an address and a key
python examples/t28_volley.py --join ADDRESS KEY # in another window, or on another computer
```

[The engine's guide](../ENGINE.md#two-players-two-computers-rollback) covers rollback and the link in more depth, and
[Playing on two computers](../ONLINE.md) is about reaching someone across the internet. For a fighting game you need
none of this: `hearthglyph new my-game --template fighter` has it already.

## The trouble with two computers

A key pressed on one computer takes a while to reach the other: a few thousandths of a second across a room, a
tenth across an ocean. A game that waited for it every frame would feel like wading. So each side plays on, guessing
that the other player is still doing what they were last doing. Mostly that's right. When the real keys arrive and
the guess was wrong, the game goes back to that frame and plays the few since then again, before anything
is drawn.

Only keys are sent, never where the ember is. Both computers work that out for themselves, from the same keys, so
they must come to exactly the same answer. That's what shapes the game below.

## The game, on its own

`Volley` is the whole game, and nothing in it knows about the network. `step` plays one frame from what each player
is pressing, and returns what happened:

```python
def step(self, first: tuple, second: tuple) -> list[tuple]:
    inputs = (first, second)
    ...
    for i in (0, 1):
        y = self.paddles[i] + inputs[i][0] * SPEED
        self.paddles[i] = max(TALL / 2, min(HEIGHT - TALL / 2, y))
```

An input is `(way, again)`: -1, 0 or 1 for the paddle, and whether space was pressed. Three rules keep
the two computers the same:

- **It counts frames, not seconds.** The ember moves `vx` a frame, whatever the clock says.
- **It asks nobody else.** No clock, no keyboard, no `random` module. The serve's angle comes from a seed that's part of
  the game, so both sides get the same one:

  ```python
  def random(self, n: int) -> int:
      self.seed = self.seed * 1103515245 + 12345 & 0x7FFFFFFF
      return (self.seed >> 16) % n
  ```

- **Everything both players share is in it.** Playing again is too: once somebody has won, `step` waits until both have
  pressed space, then starts afresh. No other message is needed for it.

To go back to a frame, the game has to be able to say how it stands, and return to it:

```python
def snapshot(self) -> tuple:
    return (self.seed, *self.paddles, *self.score, *self.again, self.x, self.y, self.vx, self.vy, self.wait)

def restore(self, saved: tuple) -> None:
    self.seed, p0, p1, s0, s1, a0, a1, self.x, self.y, self.vx, self.vy, self.wait = saved
    self.paddles, self.score, self.again = [p0, p1], [s0, s1], [a0, a1]
```

Every value that changes must be in there. One that's forgotten is the usual mistake in a game like this, and it
only shows when the line is bad. The snapshot holds numbers, not the lists themselves: a list kept in it would go on
changing with the game.

## One side of it

```python
def side(me: int) -> Rollback:
    return Rollback(Volley(), me, idle=IDLE, encode=list, decode=read_input)
```

`me` is 0 for the left paddle or 1 for the right. `encode` turns an input into something JSON can hold, and `decode`
turns it back. What arrives comes from another computer, so `read_input` checks it and raises an error at
anything that isn't an input. `Rollback` ignores a message like that:

```python
def read_input(data) -> tuple:
    way, again = data
    if type(way) is not int or way not in (-1, 0, 1) or type(again) is not bool:
        raise ValueError("not an input")
    return way, again
```

## Every frame

The scene is a `GameScene`, so `fixed_update` runs sixty times a second:

```python
def fixed_update(self, dt: float) -> None:
    for msg in self.link.poll():
        self.rollback.hear(msg)
    ...
    turn = self.rollback.advance(self.pressed)
    self.link.send(self.rollback.message())
```

Hear what's come, play a frame, send our news. `advance` is given `self.pressed` itself, not its answer: when this
side has to wait for the other it plays no frame, and doesn't ask. A lost message does no harm, because
`message()` holds every key they haven't said they have.

`advance` returns a `Turn` with two lists of events. `turn.events` are what has just seemed to happen: the paddle
flashes on a hit straight away, and if the guess was wrong nobody notices one flash. `turn.sure` are the ones that
can't change any more, a few frames later. The score is said from those, since taking back "You win!" would be worse
than being a moment late with it.

`App(play(), fps=60)` matters here: at the usual 30, news would only go out every other frame.

## A link

```python
link = Link.host(args.port)                      # link.key is made up for you
link = Link.join(address, args.join[1], port)    # on the other computer
```

The host's screen shows its address and `link.key`, and the other player types them in. Every packet is signed with the
key, so strangers can't join in or meddle, and the key itself is never sent. There are no threads: `poll()` does
everything, which is why the scene calls it while it's waiting too. `link.state` is `"waiting"`, `"open"` or
`"closed"`, and `link.reason` says why it closed, in words fit to show.

```python
def on_enter(self) -> None:
    self.app.on_close(self.link.close)
```

This tells the other side when you quit, even with ctrl+c. Without it they'd wait ten seconds to find out.

## A robot on a bad line

With no arguments you play a robot. It's a second side of the game, with `BadLine`s between that delay each message
by 5 to 8 frames and lose one in ten. `poll`, `send` and `state` make it look like a `Link`, so the scene doesn't
know the difference:

```python
def poll(self) -> list[dict]:
    for msg in self.there.arrived():
        self.rollback.hear(msg)
    self.rollback.advance(self.think)
    self.back.send(self.rollback.message())
    return self.back.arrived()
```

Try `Robot(delay=15, loss=0.4)`. Your own paddle still answers at once, and the robot's begins to jump. On a real
link, `link.spoil(delay=80, jitter=20, loss=0.1)` does the same.

## Testing it

First, that the game plays out the same from the same place:

```python
for pair in inputs:
    played.append(game.step(*pair))
end = game.snapshot()
game.restore(saved)
assert [game.step(*pair) for pair in inputs] == played and game.snapshot() == end
```

Four thousand frames of random keys, twice. If something's missing from `snapshot`, this finds it. Then two sides with a
`BadLine` each way, pressing at random, which must agree about every frame that's certain:

```python
known = min(a.known, b.known)
assert a.inputs()[:known] == b.inputs()[:known]
assert a.backs > 50 and a.desync is b.desync is None
```

`desync` is None unless the two games have come apart: the sides compare checksums as they go. The rest of the test, in
`tests/test_examples.py`, loses to the robot and plays it again, then hosts and joins over a real link on one computer.
