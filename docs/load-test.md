# Load test

How the engine holds up with many students at once, and how to check it again.

## Running it

`scripts/load_test.py` only runs against an engine on 127.0.0.1 or localhost,
never the hosted one. Give it its own data folder:

```bash
mkdir -p /tmp/clr-load
CLR_DATA_DIR=/tmp/clr-load CLR_API_PORT=8790 python -m engine.main
```

```bash
python scripts/load_test.py --data-dir /tmp/clr-load --url http://127.0.0.1:8790 --students 200 --minutes 3
```

The students (`load0000@example.test` and on) are made straight in that
database, each with a sign-in and a paired browser extension. Each one does
what CLR sees from a real student:

| Who | What | How often |
|---|---|---|
| Browser extension (device token) | `POST /telemetry/batch` with 4–20 events | every 5 s |
| Browser extension | `GET /actions/focus` | every 3 s |
| The app, open for half of them | `/state/ws`, a state pushed every 2 s | all the time |
| The app, as Now opens | `/state`, `/actions/tasks`, `/timeline/load-history`, `/actions/directives`, `/timeline/baseline` | once, in the first 10 s |
| The app, one visit to Insights | `/timeline/stats/daily` and `/hourly`, `/timeline/sessions`, `/insights/reflection` (a week each) | once |

It prints each request's median, 95th and 99th percentile latency and errors,
how far apart the WebSocket's states arrived (they should be 2 s apart), and
the engine's tick rounds from `/health`.

## Results

200 students for 3 minutes, on an Apple M2 laptop that was also running other
apps (load average about 5), with the test client on the same machine and a
SQLite database already holding about 11 minutes of earlier runs (some 200,000
rows):

| Request | Count | Median ms | p95 ms | p99 ms | Errors |
|---|---|---|---|---|---|
| `GET /actions/focus` | 11920 | 4 | 56 | 143 | 0 |
| `POST /telemetry/batch` | 7199 | 5 | 67 | 162 | 0 |
| `GET /state` | 110 | 3 | 30 | 43 | 0 |
| `GET /actions/tasks` | 110 | 3 | 6 | 11 | 0 |
| `GET /actions/directives` | 110 | 3 | 5 | 6 | 0 |
| `GET /timeline/load-history` | 110 | 5 | 14 | 29 | 0 |
| `GET /timeline/baseline` | 110 | 5 | 17 | 55 | 0 |
| `GET /timeline/sessions` | 110 | 51 | 162 | 200 | 0 |
| `GET /timeline/stats/daily` | 110 | 52 | 170 | 199 | 0 |
| `GET /timeline/stats/hourly` | 110 | 51 | 168 | 200 | 0 |
| `GET /insights/reflection` | 110 | 52 | 170 | 201 | 0 |

- WebSocket: 9,588 states, median 2.00 s apart, p99 2.08 s. No connection failed.
- Tick rounds: 200 engines, about 105 ms a round (p95 195 ms, longest 305 ms)
  of the 2 s between rounds. None was late.

While other heavy programs (an Android emulator and builds) were busy on the same
laptop, the same test gave p95s of several seconds, though the WebSocket's
states still came about 2 s apart (p99 under 4 s). Alone, each of those
requests took 2–4 ms, so they were waiting for CPU. Run it on a quiet machine
before you compare numbers.

## What changed because of it

- **One write a round for every student's reading.** Every 2 s the engine works
  out each active student's load, one student after another, and used to write
  each reading in its own transaction. Now the round's readings go in one. With
  200 students on SQLite, a round went from 72 ms to 42 ms, and writing went from
  about 33 ms to under 2 ms (the remaining 41 ms is working out the loads). On
  Postgres every transaction is also a network round trip, so the saving is
  larger there. A failed write is logged, and the readings still reach the apps.
- **`/health` shows the rounds** (`ticks`): how many engines, how long the last
  150 rounds took, and how many went past 2 s. A round past 2 s means readings
  arrive late. That is the first sign the engine needs more CPU.
- **SQLite uses write-ahead logging** (WAL), so reads don't wait for writes. This
  is for engines run on a computer; the hosted engine uses Postgres.

## How far it goes

Working out the loads takes about 0.2 ms a student on this laptop, all on one
thread, so in theory the tick round reaches its 2 s at about 10,000 active
students. Before that, request latency rises with the CPU the requests share
with the tick. Railway's CPUs are slower than an M2, so watch `ticks` on
`/health` instead of relying on these numbers.

Not tested yet: the hosted engine on Postgres. Postgres isn't installed here,
and running this against the hosted engine would make 200 accounts in the real
database. To test it, run Postgres locally and set `CLR_DATABASE_URL` for the
test engine. SQLAlchemy's default pool (5 connections and 10 more under load)
may then be the first limit.
