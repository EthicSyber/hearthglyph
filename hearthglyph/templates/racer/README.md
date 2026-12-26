# __TITLE__

A road racer, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s pseudo-3D road.

```sh
pip install -r requirements.txt
python game.py                  # race
pytest                          # the tests
```

## Playing

Steer with `←→`, hold `↑` for speed and `↓` to brake (the throttle stays on by itself at first,
as not every terminal says when a key is let go: `a` switches it). Get as far as you can before
the clock runs out; every lap puts time back on it. Passing other cars and running flat out fill
the boost meter, and when it's full, space burns it. Run into the scenery and you spin out; run
into the back of a car and you're slowed. The best distance is kept.

## Making it yours

Everything is in `course.json`:

- **`road`** is the course, piece by piece, going round and round: `["straight", 30]`,
  `["curve", 50, 3]` (a negative number bends left; a fourth number climbs or dips as it bends),
  `["hill", 60, 25]` (negative dips) and `["level", 30]` (back to flat ground). Lengths are in
  segments, from 1 to 500.
- **`start_time`** and **`lap_time`** are the seconds on the clock at the start and put back each
  lap; **`rivals`** is how many other cars (0 to 8).
- **`scenery`** is what stands beside the road: any of `"braziers"`, `"trees"` and `"rocks"`.
- **`colours`** paint the road: `sky` (top, then horizon), `fog`, and light and dark bands for
  `grass`, `kerb`, `road` and `lane` (`null` leaves a band without lines).
- **`car`** colours yours: `body`, `shine` (along the roof) and `lights` (the tail lights).

The game is `game.py`, using the engine's public API: `hearthglyph.games.drive` (`road_from`,
`DriveGame` for the race and `DriveScene` for the screen). The tests in `test_game.py` check the
course loads, a lap puts time back, and the race runs.
