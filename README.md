# claude-quota-gauge

Your real Claude Max quota %, in your terminal. The 5-hour and weekly
numbers come straight from Claude Code itself: no scraping, no stored
credentials, no estimating.

![the statusline in a terminal: model + effort, the real 5h / weekly / Fable %, and a pending count, with a bold colored session-title chip right-aligned against it on the same line, and the workload gauge line (compute / io / ram → verdict) beneath it with the dimmed `↳ claude --resume <uuid>` right-aligned against that](docs/demo.gif)

Since Claude Code v2.1.80, the statusline command is fed a `rate_limits`
field on stdin: the exact 5-hour and weekly used-percentage Anthropic's own
backend reports, as of that session's last exchange with it. This tool reads
that field directly, caches it, and surfaces it two ways: in your statusline,
and injected into every new session's context automatically. If your account
has a separate weekly pool for one model, that third number comes from
Anthropic's usage endpoint, or from a local estimate when no recent reading
is available (below). No API key is used.
[What's not included](#whats-not-included-on-purpose) lists what leaves your
machine.

The bar carries more than that one line too: a **workload gauge** that
tells an I/O-bound session apart from a compute-bound one, so you know at a
glance whether to stack jobs in parallel or run them one at a time. It
reads the same signals Activity Monitor does (CPU, GPU, RAM/swap) with no
`sudo` prompt, and it's kept fresh by a background sampler without ever
slowing a render. See [Workload gauge](#workload-gauge-io-bound-vs-compute-bound)
for how to read it. And while a session works, a third line shows
[how the work is going](#work-progress-bar): on its own, how long the turn
has run, its tool calls and the tool running now; and when the session puts
up a work progress bar for a long task, named steps, time elapsed and an
approximate time left.

If your account also has a separate weekly pool for one model (Fable, on
Claude Max) that `rate_limits` doesn't break out, that number is read live
too, from Anthropic's own usage endpoint with the token Claude Code already
holds: see [Per-model weekly pool (e.g. Fable)](#per-model-weekly-pool-eg-fable).
Only when no live reading is available (offline, pull turned off) does the
gauge fall back to a local estimate, one with a real, known blind spot (it
can't see that model's usage outside this CLI) that leans hard toward
reporting itself stale rather than showing a confident wrong number.

![MIT license](https://img.shields.io/badge/license-MIT-blue)
![macOS](https://img.shields.io/badge/platform-macOS-lightgrey)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)

## Requirements

Claude Code **v2.1.80 or newer** (check with `claude --version`): that's
the release where `rate_limits` was added to the statusline payload.
`install.sh` checks this for you and warns if you're on an older version;
either way, the statusline itself will say so plainly rather than guess.

## Quickstart

```bash
git clone https://github.com/rajanshxrma/claude-quota-gauge && cd claude-quota-gauge
./install.sh
```

The installer checks your Claude Code version, wires the statusline and
hooks into `~/.claude/settings.json` (asking first, and backing up your
existing settings), and walks you through one optional feature,
[pending tracking](#the-pendingmd-convention), explaining what it is
before asking whether to turn it on (off by default either way). That's it:
no calibration step, nothing to read off a settings page by hand. Open
Claude Code and the statusline shows your real 5h/weekly % as soon as it
first renders, usually within a few seconds. If your account also has its
own weekly pool for one model (e.g. Fable), that row appears on its own
within the first few renders: see
[Per-model weekly pool (e.g. Fable)](#per-model-weekly-pool-eg-fable).

---

## Keeping it updated

**The gauge updates itself.** A SessionStart hook looks for a new release at
the first session you start more than 24 hours after the last look, installs
it, and tells that session what changed. If the download takes longer than a
session start should wait, it finishes in the background and the next session
is told. A check that could not finish is tried again after an hour.

- **What it installs.** Published releases only, never unreleased work on
  `main`: the release's `bin/*.py`, its `commands/*.md`, and any new hook in
  `~/.claude/settings.json` (hooks are only added, after a backup, and one you
  took out stays out). A release is published only after
  [the gate](.github/workflows/release.yml) passes: the full test suite, and a
  real install, update and rollback in a throwaway home folder.
- **What it checks.** The archive must hold the version it claims and every
  script must compile on your Python before anything is replaced. If the new
  status line does not run, the previous files are put back.
- **What it contacts.** `github.com`, which serves the archive from
  `codeload.github.com`: one request per check, one more to download a
  release. Nothing about you is sent beyond what any download carries. The
  repository is fixed in the code and no setting can point it elsewhere.
- **Turning it off.** In `~/.claude/claude-quota-gauge.env`,
  `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0` tells you about a release and changes
  nothing; `CLAUDE_QUOTA_GAUGE_AUTO_WIRE=0` updates scripts but never touches
  `settings.json`. For no check at all, delete the
  `update-check-session-hook.py` entry from `~/.claude/settings.json`.
- **The first automatic update from 0.33.0 or older.** It replaces every script
  and command the gauge ships, with your edits in them, and keeps no copy. To
  keep your own rows and commands from then on, see
  [below](#your-own-rows-and-commands). `./install.sh` over 0.33.0 saves each
  file you changed beside the original as `.<date>.bak`.
- **Going back a version.** The files an update replaced are kept in
  `~/.claude/claude-quota-gauge-previous` until the next one:

  ```bash
  cp ~/.claude/claude-quota-gauge-previous/scripts/*.py ~/.claude/scripts/
  cp ~/.claude/claude-quota-gauge-previous/commands/*.md ~/.claude/commands/
  ```

  That holds until the next release. To stay on a version, also set
  `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0`. For any older one from 0.34.0 on, set
  that and run `git fetch --tags && git checkout v0.34.0 && ./install.sh` in
  your clone.

### Your own rows and commands

An update replaces the files it ships, including any you edited. Two places
are yours and, from 0.34.0 on, survive every update and every `./install.sh`:

- `~/.claude/scripts/statusline_local.py` adds rows under the quota line. It
  runs on every redraw, so keep it fast. An error in it shows as one row and
  leaves the rest of the bar alone.

  ```python
  def rows(payload):  # the JSON Claude Code gives the status line
      return ["build: green"]  # one string per row; empty ones are left out
  ```

- A command in `~/.claude/commands` that contains the text
  `claude-quota-gauge: keep`, for example in an HTML comment, is left as you
  wrote it.

### A star, asked once

The gauge asks one question, once per machine, right away: *Star
claude-quota-gauge on GitHub? One keypress, and it is how the next person
finds the gauge. [y/N]*. It asks only where someone can answer: at the end of
`./install.sh` in a terminal, in the first session after an update applies
(the session is told to put the same y/n to you before anything else), or
when you type `/gauge-star`. The question needs no account: the only calls off
the machine are the GitHub CLI's own calls to GitHub (`gh auth status`, and
whether your account has already starred it), made only in a terminal or
after you typed `/gauge-star`, never from a hook.

**It never stars anything on its own.** Only a yes stars it: through the
GitHub CLI when that's signed in, otherwise by opening the repository's page
for you to press Star. Whatever the answer, it records that it asked
(`~/.claude/scripts/.claude-quota-gauge-star-asked`) and never asks again. An
account that has already starred it is never asked, and the status line
never asks at all. `python3 ~/.claude/scripts/gauge-star.py status` shows
what it sees.

---

## How it works

1. **Claude Code hands the real numbers to the statusline command.** Every
   render, it feeds the statusline command a JSON payload on stdin that
   includes `rate_limits.five_hour.used_percentage` and
   `rate_limits.seven_day.used_percentage`: Anthropic's own backend
   figures, not a local approximation. The command is `statusline.py`, a
   thin wrapper that forwards that payload to `usage-statusline.py` (the
   quota line) and appends the [workload gauge](#workload-gauge-io-bound-vs-compute-bound)
   line beneath it, plus a [work progress bar](#work-progress-bar) line while
   the session has one set.
2. **The script prints the statusline and caches those numbers to disk**
   (`~/.claude/scripts/usage-live.json`), so other things (the
   `SessionStart` hook, the background watcher) can read the latest known
   real values without needing that stdin payload themselves.
3. **A `SessionStart` hook injects the cached numbers into every new
   session's context** automatically. Nothing to run, nothing to trigger:
   it's just there.
4. **An optional `launchd` watcher** re-checks the cache periodically and
   fires a macOS notification when a number in the cache (5-hour, weekly or
   the tracked model's) crosses a threshold.

```mermaid
flowchart LR
    A["Claude Code<br/>(rate_limits on stdin)"] --> B[usage-statusline.py]
    B -->|renders| C[statusline text]
    B -->|caches| D[(usage-live.json)]
    D --> E[SessionStart hook]
    D --> F[usage-watch.py]
    F -->|crosses threshold| G[macOS notification]
```

## Model + effort in the bar

Every statusline render also leads with the current session's own active
model and reasoning effort: e.g. `opusplan→Sonnet 5 (high)` or `Fable 5
(xhigh/fast)`: read straight from the same stdin payload (`model.id`/
`display_name`, `effort.level`, `fast_mode`). If your `model` setting is
`opusplan`, that mode alternates the live model between Opus (plan phase)
and Sonnet (execution); the bar tags it as `opusplan→` on top of whichever
sub-model is actually live at that render, so the mode stays visible even
as the underlying model flips. The tag only appears when the live model is
one opusplan can actually produce (Opus or Sonnet): a session-level
`/model` override to anything else takes that session out of opusplan mode,
and the bar shows the override bare rather than an impossible combination
like `opusplan→Fable 5`.

Claude Code invokes the statusline command separately per open session, so
if you have several terminals/tabs open on different models or effort
levels, each one's bar reflects only its own session: nothing to
configure to keep them straight.

## Session title chip

Right-aligned against the quota line, a bold filled color chip names what
this session is currently about: e.g. `checkout-flow-fixes` or a
plain-English title for a less-code-shaped session. Claude Code's own UI
shows a chip like this, but only intermittently; this reproduces it on the
one surface that renders every single time.

The title itself costs nothing extra to compute: Claude Code already
generates one and re-generates it as a session's task shifts, writing every
version into that session's own transcript file. This tail-reads the last
~64KB of that file for the newest one: no LLM call, no extra quota spent,
just data Claude Code was already writing. A hand-set custom title wins if
you've set one; a session too new to have any title yet falls back to its
first prompt, then its bare session ID.

The chip's background color is a stable hash of the session ID, so a given
terminal window keeps the same color for its whole life (surviving
`claude --resume`): the point being able to tell several concurrent
sessions apart at a glance without reading each one. It's a solid filled
block rather than colored text specifically so it stays legible in both
light and dark terminal themes without needing to know which one is active.
When the title itself shifts mid-session, the chip carries a small `▸`
marker for a few minutes so a change you weren't watching for is still
visible when you look back.

### Optional: breaking title collisions between sessions

Claude Code's own title generator can land two completely unrelated
sessions on the identical title: most commonly when both recently ran the
same slash command (e.g. several sessions all showing "AFK pre-flight
check" right after each invoked `/afk`), which defeats the whole point of
the chip: telling concurrent sessions apart at a glance.

`bin/title-collision-prompt-hook.py` (a `UserPromptSubmit` hook, wired by
`install.sh`) catches this: it checks whether the current session's title
exactly matches another currently-open session's title (tracked in
`session-title-state.json`, which every render already updates). On a
genuine collision, it asks the live Claude Code turn to write one factual
sentence about what that session is actually doing, then spend a single
`Agent` dispatch with `model="fable"` to compress that into a short,
distinctive label: the *only* way to spend against a tracked Fable
subscription pool rather than pay-per-token API credits, so this can't run
from a standalone background script. The label is cached
(`title-disambig-cache.json`, 2-hour freshness window) and the chip prefers
it over the plain colliding title whenever it's fresh; a cache miss falls
straight back to the plain title, so nothing here can block a render or add
latency: the render path is a local file read either way.

## Resuming a session from the bar

At the right edge of the workload-gauge line, the session's full resume
command, dimmed and prefixed with `↳`: e.g.
`↳ claude --resume 71bb780d-80a5-46c3-9cfa-bf3a0e0fa4bc`. It is never cut:
widths are measured per glyph (the gauge's `⚡` draws two columns, and
counting it as one was what used to push the id's last characters off the
edge), and on a terminal too narrow for both, the gauge segment on the
left gives way with an ellipsis before the id loses a character. If a long-running
session gets close to a usage limit, copy the command (skip the `↳`) and
run it in a fresh terminal window to pick the session back up. It's the
exact command, not just the bare UUID: `--resume` needs the whole ID, so a
shortened prefix won't work, and this way there's nothing to reassemble by
hand. The dim styling and `↳` mark it as a pointer/reference, distinct from
the bold session-title chip on the line above.

The chip right-aligns via `right_align()` in `usage_common.py`, and the
resume row uses the same helper with the gauge segment on the left and the
command on the right: real content starts each of those lines, so the
padding sits in the *middle* of the string, never touching either end. That distinction turned out to matter a lot in testing: Claude
Code's statusline renders through an internal component tree, not a raw
terminal, and trims each line's own leading/trailing whitespace before
display, a *solo* right-aligned line (nothing real before the padding)
would have that padding stripped outright. Keeping the chip and resume
command paired with real content on their own lines, rather than giving
either one a line to itself, is what makes plain space-padding work
reliably here: no cursor-positioning tricks, no anchor characters, no
per-line trim edge cases to work around.

## Workload gauge (I/O-bound vs compute-bound)

One line of the bar answers a different question from the rest of it: is
this machine *waiting* or *calculating* right now? That's the line between
work you can stack in parallel for free and work you have to run one job at
a time.

![the workload gauge full-screen: compute/io/ram gauges, the serialize-vs-parallelize verdict, a CPU/GPU/RAM breakdown, and the top processes eating the machine](docs/workload-demo.gif)

- **I/O-bound**: the bottleneck is waiting on something external (network, a
  download, disk, an API, CI, you typing). The chips sit idle, so overlapping
  many such jobs is basically free. Glyph `⇄`, verdict `parallelize`.
- **Compute-bound**: a chip (CPU or GPU) is pegged near 100% doing math
  (training, local inference, video encode, a big compile). A second job just
  splits the same 100%, so these run best one at a time. Glyph `⚙`, verdict
  `serialize·CPU` or `serialize·GPU` naming which chip is the wall.

A sample line, annotated:

```
⚙  compute 99%  io 41%  ram 76%  → serialize·GPU  ⚠swap
│      │           │        │          │            │
│      │           │        │          │            └─ RAM has become the bottleneck (see below)
│      │           │        │          └─ the verdict + which chip is the wall
│      │           │        └─ ram gauge: memory pressure (used %)
│      │           └─ io gauge: how much data is flowing
│      └─ compute gauge: how pegged the chips are
└─ class glyph: this is what tells you the kind of workload
```

The same elements as a reference:

| Element | Meaning |
| --- | --- |
| `⚙` | Class glyph: `⚙` compute-bound · `⇄` I/O-bound · `·` idle · `◐` mixed/not saturated |
| `compute 99%` | **Compute gauge**: the dominant chip peg, `max(CPU busy, GPU util)`. How hard the chips are actually working. |
| `io 41%` | **I/O gauge**: disk + network throughput saturation (a soft curve; 40 MB/s reads ~50%). |
| `ram 76%` | **RAM gauge**, memory pressure as used % (`100 − free`), so it reads the same direction as the other two: high = tight. |
| `→ serialize·GPU` | The verdict and the advice that follows. `·GPU`/`·CPU` names the pegged chip. |
| `⚠swap` | RAM has become the real bottleneck: you're in swap (>1 GB) or under 20% free. Trumps the chip verdict: don't stack big models. This marker fires on top of the `ram` gauge only once memory is actually the problem. |

**The number colors are intensity, not class**: green under 50%, yellow 50–79%,
red 80%+. So `compute 99%` in red means the chips are slammed; `io 41%` in green
means I/O is quiet. The glyph and verdict are what tell you *which kind* of
workload it is.

These are **two independent gauges, not a split that sums to 100**: "how
pegged are the chips" and "how much data is flowing" are genuinely separate
questions, and macOS doesn't expose a true `iowait%`, so faking one number
would be confidently wrong. The verdict is simply whichever gauge dominates.
You won't see `idle` unless *both* are low at once; a busy machine is always
one of the other three.

**How it stays fresh without lagging the bar.** A sample takes about a
second: far too slow to run on every render. So the render never samples: it
reads a cache file instantly. A small background writer (`workload-gauge.py
--watch-cache`, auto-spawned) re-samples every ~3 seconds to keep that cache
current, and self-exits after 90 seconds with no session watching, so nothing
runs when you're not using Claude Code. If the writer ever dies and the cache
goes truly stale, the line shows `⚠ stale` rather than a confident old number.

**GPU with no `sudo`.** Live GPU utilization comes from `ioreg` (the
IOAccelerator `Device Utilization %`), deliberately not `powermetrics`, so the
gauge never prompts for a password.

### Battery

On a Mac with a battery, the same line ends with a small battery cell, so the
charge is in view while a long session runs:

```
⚙  compute 12%  io 3%  ram 61%  → mixed  █▍░░ 35% 2:10
                                          │    │   │
                                          │    │   └─ time left on battery (time to full while charging)
                                          │    └─ the level
                                          └─ four cells that fill with the level, an eighth of a cell at a time
```

| State | How it reads |
| --- | --- |
| On battery, 50% and up | green |
| On battery, 20% to 49% | yellow |
| On battery, under 20% | red, breathing between two reds at each redraw; under 10% it carries `⚠` as well |
| Charging | green with `⚡`, and the edge of the fill rises a step at each redraw |
| Charged, or plugged in and held | dimmed green, still |

The level comes from `pmset -g batt`, read by the background writer, so a
redraw never waits for it. The writer reads the power source every second on
its own, apart from the slower samplers (it answers in milliseconds), and
rewrites the cell the moment the source, the state or the level changes: plug
the charger in and `⚡` shows on the next redraw. (Before 0.27.0 the change
waited for the next full sample, 9 seconds on average and up to 17.) While the Mac
runs on battery the writer samples less often (every 5 seconds, every 8 under
20%), so the gauge itself draws less from a battery that is running down.
A Mac without a battery shows no cell. `CLAUDE_USAGE_BATTERY=0` leaves the
cell out; `CLAUDE_USAGE_PROGRESS_LIVE=0` holds it still;
`CLAUDE_USAGE_PROGRESS_ASCII=1` draws it as `[#---]35% 2:10`; `NO_COLOR` is
honoured.

Run it full-screen any time for the detailed view, both gauges, the verdict,
CPU/GPU/RAM breakdown, and the top processes eating the machine:

```bash
python3 ~/.claude/scripts/workload-gauge.py          # one reading
python3 ~/.claude/scripts/workload-gauge.py --watch   # live, refreshes each second
```

## Ultracode gauge (multi-agent Workflow runs)

Claude Code sessions can orchestrate multi-agent Workflow runs ("ultracode")
that burn quota far faster than a normal turn. The bar carries a `uc:`
segment that answers the two questions that matter about them at a glance:

- **`uc: ON 12m`**, a run is live right now, and for how long. The marker
  is flipped by `bin/ultracode-mark.py on --reason "<task>"` / `off`, which
  a session (or you) runs around a Workflow launch. It carries a TTL
  (default 4h, `CLAUDE_USAGE_UC_TTL_HOURS`) judged read-side, so a session
  that dies mid-run can never leave the bar claiming a live run forever.
- **`uc: ok`** / **`uc: wait 2h 59m (week)`**, no run live; instead,
  whether one *typical* run currently fits in every pool's remaining quota,
  and if not, which pool blocks and when that clears. Judged per pool
  against the real cost your own runs have actually measured, once there's
  enough history to trust (see **Real observed cost**, below); until then,
  against rough env-tunable per-pool defaults (see
  [Configuration](#configuration)): deliberately coarse, meant to separate
  "plenty of room" from "about to cap", not to model your exact workflow.
- **`uc: ok (week thin)`** / **`uc: ok (5h in 8m)`**, still fits, but
  worth a second look: see **"Not worth it" signal**, below.

With the combined two-line statusline (`statusline.py`), the indicator
renders at the end of the **workload line**, next to the swap marker: an
active run gets the same magenta→purple gradient text Claude Code's own UI
paints the `ultracode` keyword with, phase-shifted each render so it
shimmers over time, while the idle verdicts stay dim. Standalone
`usage-statusline.py` installs get a plain `uc:` segment on the quota line
instead (the wrapper suppresses that one via `--no-uc-segment` so it never
shows twice).

![the workload line's uc indicator in its three states: dim "uc ok" when a run fits, dim "uc wait 2h 46m (week)" naming the blocking pool, and a live run rendered as "⚡ultracode ON 12m" in the magenta→purple gradient, shimmering across renders](docs/ultracode-demo.gif)

### Real observed cost

`ultracode-mark.py on` snapshots every pool's % and reset time from the
live cache the moment a run starts; `off` re-reads the cache and records
how many points each pool actually moved, appending one entry to a rolling
history file (`~/.claude/scripts/ultracode-history.json`, last 20 runs):
skipping any pool whose window rolled over mid-run, since the delta would
then reflect the reset, not the run. Once at least 3 clean samples exist
for a pool, the readiness verdict uses the *median* of the most recent
ones (a median resists a single outlier run swinging the estimate) instead
of the static `CLAUDE_USAGE_UC_COST_*` default, so the gauge gets more
accurate the more runs get properly bracketed with `on`/`off`, and quietly
degrades back to the static default whenever history is thin or a pool's
tracked model changes underneath it. Nothing to configure: this just
happens automatically as long as runs are marked.

### "Not worth it" signal

A run that technically fits can still be a bad idea to start right now,
the gauge flags that as `marginal` (never a different verdict; still fully
"ok," just with a caveat) for two reasons:

- **thin**: the headroom that would remain in a pool *after* one more
  typical run falls under `CLAUDE_USAGE_UC_MARGIN` (default 10pts).
- **reset_soon**: a pool that already has meaningful usage on it
  (`CLAUDE_USAGE_UC_RESET_SOON_PCT`, default 15pts) resets within
  `CLAUDE_USAGE_UC_RESET_SOON` (default 600s): an unused pool gains
  nothing from rolling over early, so it's never flagged for that alone. A
  pool that trips both reasons only reports "thin," the more directly
  actionable of the two.

It shows up as a parenthetical on the statusline (`uc: ok (week thin)`,
`uc: ok (5h in 8m)`), the same dim, non-escalating styling on the workload
line, and one extra sentence in the `SessionStart` hook context, the only
place the gauge nudges toward using judgment, since it has no visibility
into how big the task actually is:

> ultracode budget: ok, but thin: week only ~6pts left after. Weigh
> whether this run is worth it now vs waiting -- gauge can't see task
> size, use judgment too.

The `SessionStart` hook injects the same verdict into each new session's
context, so the session itself knows whether a run is affordable before it
considers starting one, and `--json` carries it all under an `ultracode`
key for other tooling.

### Optional: auto-mode (letting sessions start runs themselves)

Off by default. Setting `CLAUDE_USAGE_UC_AUTO=1` adds one more sentence to
the injected context: a standing, owner-granted authorization for a session
to start a Workflow run on its own judgment (no `ultracode` keyword typed)
but only while the budget verdict is ok, and always flipping the gauge's
marker so the bar shows the run the whole time it's live. Setting the flag
*is* the consent, which is exactly why it lives in your own config file and
nothing here ever turns it on for you. When the budget is tight, the same
injection explicitly tells the session **not** to self-start a run (your
own explicit request still overrides).

## Work progress bar

A session working through something long (a release, a migration, a
multi-step refactor) can put a progress bar on its own line under the
other two, so you can see how far along it is and roughly how long is left
without asking. The session sets it, marks steps as they finish, and clears
it at the end.

**What shows by itself, and what needs a `set`.** Every session gets the
third line on its own while it works: how long the current turn has been
using tools, how many tool calls it has made, and the tool running now (see
[With no bar set: the activity row](#with-no-bar-set-the-activity-row)).
Named steps, a percentage and a time left need the session to `set` a bar,
because only the session knows what the work is and how much is ahead; each
session is told how at its start, so a long task gets one without any setup
on your side. A bar that is set always takes the line over from the
activity row.

![the work progress line through a task, each frame on a light terminal and a dark one: set with four named steps and a 1h 30m estimate, a step finishing, halfway, an amber "quiet 21m" mark after nothing has moved, the green "done in 1h 42m", the row of other sessions' bars under this session's own, and then the automatic activity row of a session with no bar set: a tool running, the quiet mark, and the finished turn](docs/progress-demo.gif)

```
release 2.4 ████████▒▒░░░░░░ 50% · 2/4 ▸ test ◑ · 42m 07s in · ~35m left · migrating fixtures
```

| Piece | Meaning |
| --- | --- |
| `release 2.4` | The label the task was given |
| bar, `50%` | Steps finished out of the total. The fill moves in eighths of a cell, so a long count advances smoothly |
| `▒▒` | The step in progress, filling in a second texture of the same colour as time is spent on it: see [Live while the work runs](#live-while-the-work-runs) |
| `2/4 ▸ test` | 2 of 4 steps done; `test` is the one in progress (named steps only) |
| `◑` | Turns on every redraw while the session or its agents are writing; rests as `○` when nothing has been written for a minute |
| `42m 07s in` | Time since the bar was set, to the second |
| `~35m left` | Approximate time left: see below. `finishing` at the very end; `past estimate` when the stated time has passed before any step finished to measure a pace |
| `⚠ quiet 25m` | Yellow: nothing has updated the bar for 25 minutes. This is how a stalled run shows |
| last | The latest note, trimmed to fit the terminal |

When the last step finishes, the line turns green and reads
`✓ done in 1h 42m` for 30 minutes, then hides.

**A bar nobody keeps current expires on its own** (0.30.0). A bar is a claim
about what the session is doing now, so one left untouched stops being shown,
even while its session is busy with something else: 3 hours after its last
`set`, `step`, `note` or `eta` (`CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS`), or, for
a bar with an estimate, twice that estimate and never under 30 minutes. The
line then names the current work by itself (see
[The current work, derived](#the-current-work-derived)), so a forgotten
`clear` can no longer leave yesterday's job on screen all day. Any update
brings the bar back at once, `status` says when and why one expired, and a
bar whose session no running Claude Code holds leaves the other sessions'
row. Before that, a bar untouched for 8 hours still hides once its session
has gone quiet as well.

**One bar per session.** Each session has its own bar, which is why a bar
seen in one session isn't in another; a session that never set one shows its
activity row instead. A session can set one at the start of any long task
(the session-start line tells it how, or type `/progress <task>`). Every
session does see the others' bars, though: see
[Other sessions' bars](#other-sessions-bars).

### With no bar set: the activity row

While a session has no bar up, the line is drawn from what the session is
visibly doing, with nothing to set up:

```
working · 12m 05s in · 48 calls · ▸ Bash ◐
```

| Piece | Meaning |
| --- | --- |
| `working` | The session is in a turn and has been using tools |
| `12m 05s in` | Time since the turn's first tool call |
| `48 calls` | Tool calls so far this turn, its agents' included |
| `▸ Bash ◐` | The tool running now, with the same pulse as a bar; `last Edit` when none is running |
| `⚠ quiet 21m` | Yellow: nothing has moved for 21 minutes (`CLAUDE_USAGE_PROGRESS_QUIET_MIN`), the same mark a bar gets |

It never shows a percentage or a time left, because nothing here knows how
much work is ahead. It appears once a turn has used tools for 20 seconds, so
quick answers don't make the line come and go. When the turn ends it reads
`last turn · ✓ done in 44m · 71 calls` (for a turn that ran a minute or more)
until your next message or for 30 minutes (`CLAUDE_USAGE_PROGRESS_DONE_MIN`),
and it hides under the same 8 hour rule as a bar. A bar set with
`work-progress.py set` or `/progress` replaces it at once, and it comes back
when the bar is cleared.

It comes from a small hook, `work-activity-hook.py`, that `install.sh` adds
on `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure` and
`Stop`. The hook runs async, so it never holds up a tool call (about 30 ms
of its own, off the critical path), and writes one small file per session,
`~/.claude/scripts/work-activity-<session>.json`, which is removed with the
session's other files once the session has ended. Upgrading from an earlier
version: the daily auto-update brings the hook and wires it for you (see
[Keeping it updated](#keeping-it-updated)); it shows from the session after.
`CLAUDE_USAGE_PROGRESS_AUTO=0` turns the activity row off and stops the hook
from recording.

### The current work, derived

With no bar showing (none set, cleared, or expired), the line leads with the
current work, read from live signals at every redraw, in this order:

1. **The newest commit of the repo the session works in**, while it is under
   2 hours old (`CLAUDE_USAGE_PROGRESS_COMMIT_HOURS`). The repo is the one
   the session last edited a file in or ran a command in (`cd <dir>`,
   `git -C <dir>`), as the activity hook records it, else the session's
   working directory.
2. **A long job this session has running** that the gauge knows of: an
   [ultracode run](#ultracode-gauge-multi-agent-workflow-runs) marked with
   `ultracode-mark.py on`.
3. Else the activity row alone, as above.

```
◌ my-app · fixed the login redirect · 12m ago · working · 3m 10s in · 14 calls · ▸ Bash ◐
◌ ultracode · audit of the payments module · 40m in
```

| Piece | Meaning |
| --- | --- |
| `◌` | Derived: the gauge read this, no session set it (`~` with `CLAUDE_USAGE_PROGRESS_ASCII`). A bar a session sets never has it |
| `my-app · fixed the login redirect` | The repo and its newest commit's subject |
| `12m ago` / `40m in` | How old the commit is, or how long the job has run |
| the rest | The activity row, while the session is in a turn |

Nothing is kept between redraws but a commit's time and subject, stored
under the commit's hash (`~/.claude/scripts/work-derived-commits.json`),
which can never mean anything else: the hash is read from the repository's
own files every redraw (git itself runs only for a commit not seen before,
and never on a redraw that has a bar), so a new commit, a `set`, a `step`, a
`clear` or an expiry shows on the very next redraw. It costs about 1.5 ms a
redraw in a repo, nothing outside one. `CLAUDE_USAGE_PROGRESS_DERIVED=0`
turns the derived label off and leaves the activity row.

### Other sessions' bars

When other sessions have a bar up, a compact row under this session's own
lists them, newest first, at most three, so a long task in another terminal
stays in view:

```
other sessions  api migration · 50% · ~30m  │  data import · 20% · ~1h 30m
```

Each entry is `<label> · <percent> · ~<time left>` (`✓ done` for 30 minutes
after one finishes). A session counts as live while its bar was touched, or
its transcript written, in the last 2 hours; with none live the row isn't
there at all. It fits the terminal by shortening labels and then dropping
the oldest entries. `CLAUDE_USAGE_PROGRESS_OTHERS=0` hides it (or sets how
many to list), and `CLAUDE_USAGE_PROGRESS_OTHERS_HOURS` sets the window.

### When the bar can't be drawn

The row never just disappears on an error. If this session's bar file can't
be read, or drawing it fails, the row says so in a few words,
`progress: this session's bar can't be read; /progress sets it again` or
`progress: couldn't draw the bar (ValueError)`, and the rest of the status
line draws as usual. 0.27.0 also closed the ways the row could vanish or
break:

| Case | What happens now |
| --- | --- |
| A shell without `CLAUDE_CODE_SESSION_ID` | `work-progress.py` takes the session from Claude Code's own registry of running sessions (`~/.claude/sessions/<pid>.json`) for the Claude Code process above it |
| The session id changes under a running session (a cleared or resumed conversation) | The bar follows its Claude Code process: the status line keeps drawing it, and the next command moves it to the new id |
| A redraw during a write | Writes go through a temporary file and a rename, so a redraw sees the old bar or the new one, never half of one (tested under a stream of writes) |
| Untouched for 8 hours in a session still working | Stays up with its `quiet` mark (above) until it expires (0.30.0: 3 hours untouched, or twice its estimate); the line then names the current work |
| A narrow terminal, a long label or step, wide characters (Japanese, emoji) | Widths are measured in terminal columns; past the note and the clock, the label, the step name and the bar shrink in turn, and a row still too wide is cut at the edge, never wrapped |
| A newline, tab or escape code in a label, step or note | Removed before drawing, so the row stays one clean line |
| A step name with a comma in it | `set --step "build, then sign" --step ship` (repeat `--step` for each) |
| A terminal whose encoding can't carry a character | The character is replaced; the status line is drawn (it used to fail as a whole) |
| An estimate whose time has passed | `past estimate` until a finished step gives a pace, never a negative time |
| Many commands at once, from one session or many | One lock serializes the writes; every step counts |
| Bars of sessions that have ended | Removed by the next command or session start once no running Claude Code holds the session and nothing has touched the bar or its transcript for 2 hours (24 when Claude Code keeps no registry) |

### Commands

```bash
wp() { python3 ~/.claude/scripts/work-progress.py "$@"; }

wp set "release 2.4" --steps "build,review,test,ship" --eta 1h30m
wp step build             # or plain `wp step`: finishes the current step
wp note "migrating fixtures"
wp eta 40m                # restate the estimate, counted from now
wp status                 # everything the bar knows; --json for scripts
wp clear
```

| Command | What it does |
| --- | --- |
| `set LABEL [--steps a,b,c \| --total N] [--eta DUR]` | Starts a bar. Run again with the same label while it's going, it re-plans and keeps the clock and the finished steps (`--restart` starts over). Also takes `--note`, `--done N`, `--quiet-min N`, and `--step NAME` (repeated, for names with commas) |
| `step [NAME]` (or `done`) | Marks `NAME` finished, or the current step. Steps finish in any order, so parallel lanes count correctly; a unique prefix of a name is enough |
| `bump` | Marks the current step finished |
| `note TEXT` | Replaces the note; no text clears it |
| `eta DUR` / `eta off` | Restates the estimate, counted from now: `45m`, `1h30m`, `1.5h`, or plain minutes |
| `status [--json]` | Steps, elapsed time, how the time left was worked out, time since the last update, and whether the bar is showing |
| `segment [--width N] [--ascii]` | The line itself, exactly as the status line draws it |
| `clear` | Removes the bar |

`step`, `bump` and `note` take `--note` and `--eta` too, so one command can
finish a step and restate the estimate.

**One bar per session.** Every command acts on the calling session's own
bar: Claude Code sets `CLAUDE_CODE_SESSION_ID` in every shell a session
runs, so there's nothing to pass. From a plain terminal, pass `--session
<id>` (the id in the bar's `claude --resume <id>`). Two sessions side by
side each get their own bar, and neither can change the other's; each sees
the other's only on the compact row of other sessions' bars.
State lives in `~/.claude/scripts/work-progress-<session>.json`, written
atomically under a lock, so parallel lanes finishing at the same moment all
count; the bars of sessions that have ended are removed (see the table
above). A missing file draws nothing, an unreadable one says so in a few
words, and either way the rest of the status line is left alone; a command
with nothing to act on says so on stderr and exits 0, so it never fails the
command chain around it.

### How the time left is worked out

Two figures, blended. The **estimate** is the one the session stated
(`--eta`); it knows what the remaining work looks like. The **pace** is
measured: time per finished step so far, times the steps left, less the
time already spent on the current one. It needs at least a minute of
finished work behind it, so steps ticked off right after `set` don't count
as a pace. The pace's weight is the share of steps finished since the
estimate was given: an even mix halfway through four steps, three parts
pace to one at three of four. Restating the estimate (`eta 40m`) gives it
full weight again, since a fresh estimate already accounts for the pace so
far. An estimate whose time has passed is dropped rather than counted as
zero.

The result is rounded to what an estimate can claim (the nearest minute
under 10 minutes, 5 minutes under an hour, 10 minutes beyond) never goes
below zero, and reads `finishing` under 90 seconds. The `~` is there
because it is an estimate.

### Live while the work runs

Between one finished step and the next, the row keeps moving so you can
watch the work instead of waiting for it. Every live piece shows only what
really happened:

- **The clock counts seconds** (`42m 07s in`), so each redraw moves it.
- **The fill creeps through the step in progress.** From the end of the
  finished steps, a second texture in the same colour (`▒`, or `=` in ASCII
  mode) grows with the time spent on the current step, measured against
  what a step is expected to take: the measured pace, or else the stated
  estimate shared over the steps left. It stops at nine tenths of the step,
  so it never reaches the next step's mark: only a finished step moves
  the bar there. The percentage and the `2/4` count still count finished
  steps only. With no pace and no estimate there is nothing to measure
  against, and nothing creeps.
- **A pulse beside the step's name** (`◐ ◓ ◑ ◒`, or `| / - \` in ASCII mode)
  turns on every redraw while something was written in the last minute:
  the session's own transcript, a transcript of one of its agents, or a
  file in its tasks folder. When nothing has been written for a minute it
  rests as `○` (`.` in ASCII mode). The paths come from the status line's
  own input, and the check reads a handful of file times, never a walk of
  the whole projects folder.
- **The time left counts down** with the clock, as before.

When the terminal is narrow, the note is trimmed first, then the clock
drops its seconds, then the note goes, then the elapsed time.
`CLAUDE_USAGE_PROGRESS_LIVE=0` turns all of this off and draws the row
exactly as 0.22.1 did.

**The status line's timer.** Claude Code redraws the status line when the
conversation changes and, with `refreshInterval`, on a timer as well; the
timer is what keeps the row moving while a long step runs quietly.
`install.sh` sets it to 2 seconds:

```json
"statusLine": { "type": "command", "command": "python3 ~/.claude/scripts/statusline.py", "refreshInterval": 2 }
```

**What the timer costs.** Measured on the machine this was built on (Apple silicon, Python 3.14, a week of about 1.2 GB of transcripts): one redraw of the whole status line takes about 70 ms of wall time and about 77 ms of processor time across its two small Python processes. At one redraw every 2 seconds that is 30 redraws a minute, about 2.3 seconds of processor time a minute, or roughly 4% of one core, for each open session while it sits idle; redraws Claude Code makes for conversation updates come on top. If that is more than you want, a longer `refreshInterval` keeps everything working and only moves the row less often between updates.

### Having sessions keep it current

The bar is only as good as its updates. Every session is told at its start,
in one line from the `SessionStart` hook, that the bar exists and how to set
it, step it and clear it, so sessions put one up for long work on any
machine with the gauge installed (`CLAUDE_USAGE_PROGRESS_HINT=0` leaves the
line out). To hold sessions to it more firmly, add something like this to
your `CLAUDE.md`:

```markdown
## Progress bar
For any task with several steps or longer than about 20 minutes:
- at the start: `python3 ~/.claude/scripts/work-progress.py set "<short label>" --steps "<a,b,c>" --eta <estimate>`
- as each step finishes, in the same turn: `python3 ~/.claude/scripts/work-progress.py step <name>`
- when the estimate stops being right: `python3 ~/.claude/scripts/work-progress.py eta <new estimate>`
- when the work is delivered: `python3 ~/.claude/scripts/work-progress.py clear`
The time left is an estimate: give an honest one, never padded or trimmed.
```

Or type `/progress <what you're about to do>` to have the session set one
up, and `/progress` alone to see where it stands.

**Cost.** `statusline.py` reads the bar in-process, the same way it reads
the ultracode marker: a session with no bar pays one file-existence check
per render, plus one more and a read of its activity record (under 1 KB)
for the activity row, and a session with a bar reads a file under 1 KB. The row of other
sessions' bars lists the bar files in `~/.claude/scripts` and reads each
(a few, under 1 KB each) once per render. No extra process either way.

**Display.** Colour follows [`NO_COLOR`](https://no-color.org).
The row is drawn in one calm hue, the bar, the numbers and the note alike,
with nothing dimmed, so it reads as a single quiet line on a light terminal
and on a dark one; only the amber `quiet` mark and the green `done` stand
apart. `CLAUDE_USAGE_PROGRESS_COLOR` changes the look (`plain`, `accent`, or
a 256-colour number), and `NO_COLOR` removes colour altogether.

`CLAUDE_USAGE_PROGRESS_ASCII=1` (or `--ascii`) draws `[####----]` for
terminals without block characters. The bar is a tenth of the terminal's
width (8 to 20 cells) unless `CLAUDE_USAGE_PROGRESS_WIDTH` or `--width`
sets it, and the line trims its note, then drops the clock's seconds, then
the note, then the elapsed time, rather than wrap.

### Hands off the Mac

When a job is about to drive the Mac's pointer or keyboard (a UI test
dragging across an app, say), it can put a red row at the top of the bar,
`✋ HANDS OFF THE MAC — UI test is dragging across the app · about 4 min left`,
so you know to leave the Mac alone until it's gone:
`python3 ~/.claude/scripts/hands-off-flag.py set --reason "..." --minutes 4 --pid $$`,
then `clear`, or `hands-off-flag.py run --reason "..." --minutes 4 -- <command>`
to wrap a command. The row goes away by itself when the owning process exits
or 30 minutes after its estimate. It costs one file-existence check per render.

## Configuration

`install.sh` copies `config/claude-quota-gauge.env.example` to
`~/.claude/claude-quota-gauge.env` for you (skipped if either that file or
the pre-0.7.0 `~/.claude/usage-calibrator.env` already exists: the old
name still works, it's just no longer the default). Uncomment what you
need: it's loaded automatically, including by the statusline command, the
`SessionStart` hook, and `launchd`, none of which see your shell profile.

| Variable | Default | What it does |
|---|---|---|
| `CLAUDE_USAGE_PENDING_FILE` | `./PENDING.md`, then `~/.claude/PENDING.md` | See the PENDING.md convention below |
| `CLAUDE_USAGE_TRACK_MODEL` | `fable` | Which model's own weekly pool to show: see below |
| `CLAUDE_USAGE_OAUTH_PULL` | `1` | Read that pool live from Anthropic's usage endpoint (0.32.0); `0` turns the pull off and the gauge estimates instead: see below |
| `CLAUDE_USAGE_LIVE_MAX_AGE_S` | `1800` | How old (seconds) a live reading may be before the estimate takes over until the next pull |
| `CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS` | `12` | Hours a calibration can go unverified before the tracked-model estimate reports stale: see below |
| `CLAUDE_USAGE_FABLE_DRIFT_THRESHOLD` | `2` | Points of *unexplained* weekly-all-models movement (beyond what local usage accounts for) before the estimate reports stale immediately: see below |
| `CLAUDE_USAGE_ALERT_THRESHOLD` | `85` | % that triggers a desktop notification |
| `CLAUDE_USAGE_THEME_WATCH` | unset (off) | macOS-only: flags UI theme staleness in the background, see below |
| `CLAUDE_USAGE_UC_COST_5H` | `20` | Points of the 5h pool one typical multi-agent Workflow run is assumed to burn: see the ultracode gauge above |
| `CLAUDE_USAGE_UC_COST_WEEK` | `6` | Same, for the weekly pool |
| `CLAUDE_USAGE_UC_COST_TRACKED` | `8` | Same, for the tracked model's weekly pool (only if per-model tracking is on) |
| `CLAUDE_USAGE_UC_BUFFER` | `3` | Reserve points kept free on every pool on top of the assumed cost |
| `CLAUDE_USAGE_UC_TTL_HOURS` | `4` | Hours before an ultracode active-marker expires on its own |
| `CLAUDE_USAGE_UC_AUTO` | unset (off) | Standing consent for sessions to self-start Workflow runs: see the ultracode gauge above |
| `CLAUDE_USAGE_UC_MARGIN` | `10` | Points. Below this much post-run headroom, a pool is flagged `"thin"`: see ["Not worth it" signal](#not-worth-it-signal) |
| `CLAUDE_USAGE_UC_RESET_SOON` | `600` | Seconds. A pool resetting this soon or sooner is a `"reset_soon"` candidate: see above |
| `CLAUDE_USAGE_UC_RESET_SOON_PCT` | `15` | Points already used. `"reset_soon"` only fires above this much usage on the pool: see above |
| `CLAUDE_USAGE_SWITCH_BLOCK_PCT` | `0` (annotate only) | Deny a `/model` switch onto the tracked model once its weekly % is at or past this: see [Model-switch guard](#model-switch-guard-and-prompt-cache) |
| `CLAUDE_USAGE_PROGRESS_QUIET_MIN` | `20` | Minutes without an update before the progress bar shows `⚠ quiet`; `0` turns the mark off: see [Work progress bar](#work-progress-bar) |
| `CLAUDE_USAGE_PROGRESS_STALE_HOURS` | `8` | Hours untouched before a progress bar hides, once its session has gone quiet too |
| `CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS` | `3` | Hours untouched before a progress bar without an estimate expires, however busy its session is (one with an estimate: twice it, at least 30 minutes); `0` turns expiry off |
| `CLAUDE_USAGE_PROGRESS_DERIVED` | `1` (on) | `0` turns off the derived current-work label shown when no bar is up: see [The current work, derived](#the-current-work-derived) |
| `CLAUDE_USAGE_PROGRESS_COMMIT_HOURS` | `2` | Hours a repo's newest commit counts as the current work |
| `CLAUDE_USAGE_PROGRESS_DONE_MIN` | `30` | Minutes a finished progress bar stays up with its total time |
| `CLAUDE_USAGE_PROGRESS_WIDTH` | a tenth of the terminal, 8-20 | Progress bar length in cells |
| `CLAUDE_USAGE_PROGRESS_ASCII` | unset (off) | Draw the progress bar in ASCII (`[####----]`) for terminals without block characters |
| `CLAUDE_USAGE_PROGRESS_COLOR` | `calm` | The progress row's look: `calm` (one hue for the whole row, nothing dimmed), `plain` (the terminal's own text colour), `accent` (a warm bar with dimmed details), or a 256-colour number to use as the hue |
| `CLAUDE_USAGE_PROGRESS_APPEARANCE` | unset | `light` or `dark` picks the deeper or the lighter tone of `calm`; unset uses a middle tone that reads on both |
| `CLAUDE_USAGE_PROGRESS_OTHERS` | `3` | How many other sessions' bars the row under this session's lists; `0` hides the row: see [Other sessions' bars](#other-sessions-bars) |
| `CLAUDE_USAGE_PROGRESS_OTHERS_HOURS` | `2` | Hours within which another session's bar or transcript must have changed for it to be listed |
| `CLAUDE_USAGE_PROGRESS_PRUNE_HOURS` | `2` (`24` without Claude Code's session registry) | Hours untouched before the bar of a session that has ended is removed |
| `CLAUDE_USAGE_PROGRESS_AUTO` | `1` (on) | `0` turns off the automatic activity row and stops its hook from recording, see [With no bar set: the activity row](#with-no-bar-set-the-activity-row) |
| `CLAUDE_USAGE_PROGRESS_HINT` | `1` (on) | `0` leaves out the session-start line that tells each session how to set a bar |
| `CLAUDE_USAGE_BATTERY` | `1` (on) | `0` leaves the battery cell out of the workload line: see [Battery](#battery) |

## The PENDING.md convention

A sibling to `CLAUDE.md`/`AGENTS.md`: a plain markdown file of parked issues,
one `## ` heading per item, written with enough detail that a cold session
can pick one up without re-deriving context. `usage-statusline.py` counts the
headings (excluding ones with "RESOLVED" in the title) and surfaces it as
`pending: N` in your statusline, a standing, ambient reminder that
something's still open. See `examples/PENDING.md` for the shape.

![parking a thought with /pending mid-session: the statusline's pending count goes from 5 to 6 on the very next render](docs/pending-demo.gif)

Off by default, on purpose, `pending: N` only appears once a `PENDING.md`
actually exists. `install.sh` walks you through this explicitly (explains
it in full, then asks) rather than either hiding it in the README or
turning it on unasked; decline and it stays off, exactly as designed.

Run `/pending <what's parked>` to add one from inside a Claude Code session:
it finds the right file (same resolution order as above), creates it from
the template if it doesn't exist yet, and inserts your item as a new
newest-on-top `## ` heading without touching anything already there.

## Model-switch guard and prompt cache

Three Claude Code 2.1.251 additions, each folded in where it belongs. All of
them are no-ops on an older CLI: the hook events never fire and the payload
fields are simply absent.

**Model switches are annotated with live usage.** `install.sh` wires
`bin/model-switch-hook.py` to the `PreModelSwitch` and `PostModelSwitch`
events. Before a `/model` switch applies, the hook puts the real 5h/weekly
% (and the tracked model's weekly %, live or estimated, when the switch lands
on that model) into the transcript as a system message, so the numbers are in
front of Claude at the exact moment it's deciding to move onto a scarcer
pool, not discovered a few turns later from the bar. Set
`CLAUDE_USAGE_SWITCH_BLOCK_PCT=95` (any %) to go further and *deny* a switch
onto the tracked model once its weekly % is at or past that: a pool that's
already spent just converts the next prompt into a rate-limit error. Off by
default.

**A session that runs on the tracked model directly now recalibrates.** The
`PostModelSwitch` half marks the tracked model as freshly used whenever a
session moves onto or off it: the same trigger an Agent dispatch with
`model=<tracked>` already had. That closes the gap the per-model tracking
section below warns about from the other side: a session sitting *on*
Fable (`/model fable`, or a settings pin restored on resume) never
dispatches an Agent for it, so before 0.20.0 its whole usage rode on the
blind max-age/drift backstop.

**The bar shows whether the prompt cache is warm.** From the new
per-session `prompt_cache` object: `cache: warm 91% (42m left)` while the
cached prefix is inside its TTL, `cache: cold (~45k to rewarm)` once it
isn't. The 5h/weekly numbers say how much pool is left; this says how
expensive the *next* prompt is: the one thing worth a glance before
stepping away from a long session and coming back to it. It's per-session,
so it's rendered straight from the payload and never written to the shared
`usage-live.json`. On a resumed session the `SessionStart` hook also names
the re-cache cost Claude Code reports (`cache_invalidation_reason`,
`re_cache_cost_tokens`) in one clause, and stays silent when the cache
survived the resume.

Behind a Claude apps gateway with a spend limit, `rate_limits.spend_limit`
renders as a third window (`spend: 63% (resets 5d 3h)`) with the same
caching, fallback, and SessionStart treatment as the 5h/weekly ones; its %
can run past 100 once the limit is exceeded and is shown as-is.

## Per-model weekly pool (e.g. Fable)

`rate_limits` only exposes two real numbers: 5-hour and weekly-all-models.
If your account has its own separate weekly pool for one model (Fable, on
the Claude Max plan, has its own row on `claude.ai/settings/usage` distinct
from the shared pool) that figure never reaches the status line through
`rate_limits`. Since 0.32.0 the gauge reads it from the same place Claude
Code's own `/usage` screen does: Anthropic's usage endpoint
(`GET https://api.anthropic.com/api/oauth/usage`), which reports every
weekly pool the account has (the shared one and each model-scoped one)
with its real percentage, reset time, and the scoped pool's share of the
whole weekly budget.

**How the read works, and what it never does.** `bin/usage-oauth-pull.py`
reads the OAuth token Claude Code already holds for this machine (the macOS
keychain item `Claude Code-credentials`, or `~/.claude/.credentials.json`
when there is none), uses it for one request inside that process, and never
writes, prints or logs it. The request carries that token, and no prompts,
code or file names. Percentages, reset times, shares and the limits' names
and severity land in `~/.claude/scripts/usage-oauth.json`. The pull runs
detached, at most once every five minutes (every two while it keeps
failing), and never on a render's critical path: a redraw reads
the last file and, if that is stale, starts one pull in the background
(one at a time, under a lock file) without waiting for it. Any failure
(no token, offline, a 401, a response it cannot read at all) leaves the
previous file in place, and once that reading is too old the gauge falls back
to the estimate below. A response that can be read but lacks the tracked
model's limit does replace the file, and the bar moves to the estimate at
once; if that is stale, it shows the last known % marked
`(refreshes next msg!)`. `/gauge-calibrate` pulls at once. The pull is on by
default; `CLAUDE_USAGE_OAUTH_PULL=0` turns it off entirely. The row then
reads e.g. `fable: 80% (resets 4d 22h)`, and `--json` says where the number
came from (`"source": "live"`) along with the pool's share of the weekly
budget (`"share": {"used_of_weekly": 40, "allowance_of_weekly": 50}`:
half the week's budget is Fable's, and 40 of those 50 points are used).

A reading counts as live for `CLAUDE_USAGE_LIVE_MAX_AGE_S` seconds (default
30 minutes) and only inside the window it was read in; past that, or after
the window resets, the estimate takes over until the next pull succeeds.

**The fallback: a local, cost-weighted projection.** Before 0.32.0 this was
the only way to show the number at all, and it stays as the fallback: one
real read derives a weekly cap (`bin/usage-calibrate-fable.py`), and
`bin/tokens-since.py` projects live local usage against that cap on every
render. Each successful live pull re-anchors this calibration to the real
reading (when the two have drifted three points apart, or the anchor is
six hours old), so the fallback always starts from the truth. Its known
limitation is unchanged: it only sees usage of the tracked model through
*this* Claude Code CLI, and quietly falls behind on usage through
claude.ai web, mobile or another machine, which is exactly why the live
reading now comes first. When the fallback is the one showing, it keeps
flagging itself stale rather than showing a confident wrong number: after
`CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS` (default 12h) without re-anchoring,
or the moment the real weekly-all-models % has moved more than
`CLAUDE_USAGE_FABLE_DRIFT_THRESHOLD` points (default 2) beyond what local
usage since the anchor accounts for. Staleness starts out calm in the bar:
the last known % stays up, marked `(refreshes next msg!)`. Once it has lasted
longer than `CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS`, the mark gives the hours
(`stale 13h`) and names `/gauge-calibrate`. With no last known number, the
row reads `stale, run /gauge-calibrate` from the start.

**The count never slows the status line.** A week of transcripts can run
past a gigabyte, so the redraw doesn't count them itself: it reads the
totals of the last finished count and returns at once. When those are more
than 20 seconds old it starts one fresh count in the background (one at a
time, under a lock file) and doesn't wait for it. The count is
incremental: `tokens-since.py` remembers, per transcript file, how far it
has read, and reads only what was added since, so a refresh usually takes
a fraction of a second. A count that is late or has failed doesn't make the
estimate stale; it keeps projecting from the last finished one, and the bar
names the count's age (`counted 7m ago`) only once it is over five minutes
old. In the first seconds of a new week, before any count of it has
finished, the row reads `counting…`. `CLAUDE_USAGE_SCAN_WAIT=1` makes a
redraw count in place instead, for scripts that need the exact figure.

**Recalibrating by hand is now the exception.** `/gauge-calibrate` first
runs the pull (`usage-oauth-pull.py --force`) and, when it reports the
tracked model's pool, takes no % from the page, because the pull itself
re-anchored the calibration (run silently by a hook, it stops there; run by
you, it still reads the free limit resets below); only when nothing live
comes back does it read the % for whatever `CLAUDE_USAGE_TRACK_MODEL` is set
to (default `fable`) off `claude.ai/settings/usage` as well. The three silent
triggers from v0.10.0 still exist for the fallback: a `PostToolUse` hook
on Agent-tool dispatches of the tracked model
(`bin/fable-agent-posttooluse-hook.py`), the SessionStart check, and the
`UserPromptSubmit` backstop (`bin/fable-stale-prompt-hook.py`). The last two
stay quiet while the live reading is showing, since nothing is stale then; a
dispatch still asks for one fresh pull at your next prompt. A 0% reading
can't derive a cap, so it keeps whatever cap is already on file rather than
discarding it.

### Free limit resets

The usage page sometimes offers a few free **limit resets** (for example one
weekly reset and three for a model's own pool), each with its own expiry.
Neither `rate_limits` nor the usage endpoint carries them, so the gauge
keeps what you record and shows it small:

- **The status line** gets one short token while any are left: `⟲4`. It
  reads `⟲4!` (amber, unless `NO_COLOR` is set) when one expires within 72
  hours, and `⟲4?` when the reading is over two weeks old. A reset past its
  expiry drops out of the count on its own. Nothing recorded, or none left,
  shows nothing at all.
- **One line on demand:** `usage-calibrate-fable.py --show-resets` prints,
  e.g. `Free resets: 4 (1 weekly, use by Thu 10 Dec 5:00 PM ET; 3 Fable, use
  by Tue 9 Mar 2027), as of Tue 1 Dec`, ending `as of <date>, re-check` once
  the reading is over 14 days old. `usage-statusline.py --json` carries the
  same data under `free_resets`.

`/gauge-calibrate` reads the resets block while it is on the usage page; to
record them by hand:

```bash
python3 ~/.claude/scripts/usage-calibrate-fable.py \
  --reset "weekly,1,2026-12-10T17:00:00-05:00" --reset "Fable,3,2027-03-09"
```

Each `--reset` is `KIND,COUNT,EXPIRY[,NOTE]`; the expiry is an ISO date-time
with its zone, or a bare date when the page names only a day (it then counts
through the end of that day). Passing any `--reset` replaces the stored list,
`--no-resets` records that there are none, `--as-of` dates the reading
(default now), and a call with only a % leaves the stored resets alone. They
live in `~/.claude/scripts/usage-free-resets.json`, apart from the
calibration, so nothing about how the percentages are worked out changes.

## Optional: UI theme staleness (macOS only)

Claude Code's light/dark theme resolves once when a session launches and is
never hot-reloaded: if your OS appearance flips while a session sits open
(sleep/wake, a scheduled Dark Mode switch, or you just change it), that
session's colors silently go stale with no visible signal, and no external
process can re-apply the theme for you. The only supported mid-session fix
is running `/config theme=auto` yourself.

This add-on can't change that (nothing can) but it can catch the drift.
Set `CLAUDE_USAGE_THEME_WATCH=1` and a `UserPromptSubmit` hook
(`bin/theme-watch-prompt-hook.py`, wired by `install.sh`) checks the real OS
appearance against what the session's theme actually launched under, and
tells Claude in the background (never in the visible statusline bar) the
first time it notices a mismatch, so it can flag it to you unprompted. It
re-arms if the OS flips again, and stays quiet once the appearance matches
what the session launched under (or the session restarts): there's no way
to see whether `/config theme=auto` actually ran, so it never assumes a fix
happened it can't verify.

## Optional: background watcher

`launchd/com.example.claude-usage-watch.plist.example` runs `usage-watch.py`
every 15 minutes and fires a native macOS notification when a number in the
cache (5-hour, weekly or the tracked model's) crosses your threshold. The
5-hour and weekly numbers only arrive while a Claude Code session's
statusline is actively rendering, so if you go hours without opening Claude
Code, the watcher is alerting on the last real reading it has, not a live
one. It never estimates those two. The tracked model's number can be the
[local estimate](#per-model-weekly-pool-eg-fable); the watcher notifies you
once when that estimate goes stale, and checking it can start the same usage
pull a redraw does.

```bash
sed "s|__HOME__|$HOME|g; s|__PYTHON3__|$(command -v python3)|g" \
  launchd/com.example.claude-usage-watch.plist.example > ~/Library/LaunchAgents/com.claude-usage-watch.plist
launchctl load ~/Library/LaunchAgents/com.claude-usage-watch.plist
```

Not wired up by `install.sh`: the paths are machine-specific, so this is
opt-in and one command.

## Why I built this

I'm on the Max plan and kept getting surprised by the weekly cap mid-session
with zero warning. For a while this ran entirely on a cost-weighted local
estimate, calibrated by hand against `claude.ai/settings/usage`: it
worked, but it was an approximation with a manual step for every number.
Once Claude Code started handing the real percentage straight to the
statusline command, there was no reason to keep estimating the 5-hour and
weekly-all-models figures: those now show the exact same number the
settings page does, automatically, with nothing to calibrate. A separate
model's weekly pool (Fable) isn't in that payload. Since 0.32.0 it is read
from Anthropic's usage endpoint, on by default, and the old estimate is the
fallback when no recent reading is available.

## What's not included, on purpose

- **A row for every model's weekly pool**: the bar shows one, the model
  `CLAUDE_USAGE_TRACK_MODEL` names. `usage-oauth-pull.py --json` prints every
  pool the gauge read from Anthropic's usage endpoint.
- **Email/push delivery**: the watcher uses stock macOS `osascript` only.
  No SMTP, no third-party notification service, nothing account-specific.
- **Stored credentials of any kind**: nothing here logs into `claude.ai`,
  stores a session cookie, or holds an API key. By default it does read the
  sign-in token Claude Code already stores, sends it only to
  `https://api.anthropic.com/api/oauth/usage`, and keeps no copy;
  `CLAUDE_USAGE_OAUTH_PULL=0` turns that off (see
  [above](#per-model-weekly-pool-eg-fable)).
- **Data sent anywhere else**: the only other address the scripts contact on
  their own is GitHub, to [look for a release](#keeping-it-updated). The
  [star question](#a-star-asked-once) goes through the GitHub CLI, and
  `/gauge-calibrate` can have Claude open `claude.ai/settings/usage` in your
  browser. Claude Code's transcripts are read on your machine, for token
  counts and session titles. What the hooks add to a session, such as your
  percentages, goes to Anthropic with the rest of that conversation.
- **`launchd` auto-registration**: a template is provided, but `install.sh`
  won't load it for you; the Python interpreter path and your username are
  yours to fill in, one `sed` command, above.
- **Linux/Windows, today**: the scripts are plain Python and would run
  anywhere; only the notifier (`osascript`) and installer's hook-wiring
  assume macOS + `~/.claude/`. Not shipped, not tested.
- **Support for Claude Code < v2.1.80**: `rate_limits` doesn't exist on
  older versions. The statusline says so plainly rather than guessing.

## License

MIT: see [LICENSE](LICENSE).
