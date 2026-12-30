# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning follows
[Semantic Versioning](https://semver.org/).

## [0.34.1] - 2026-12-30

### Fixed
- **The usage pull reads the 5-hour limit under Claude Code's own name for it,
  `session`.** It only knew `five_hour`. The 5-hour number on the status line
  was never affected: it comes from Claude Code itself. A limit the pull does
  not know is now named in its output and in `usage-oauth.json` instead of
  disappearing.
- **The README and the installer say where data goes.** The README still said
  the status line's input was the only source and that nothing was estimated,
  and `install.sh` called the per-model number opt-in. Since 0.32.0 the gauge
  also reads Anthropic's usage endpoint, by default, and estimates when it
  cannot.
- **No test asks the keychain for the sign-in token.** Four did.

## [0.34.0] - 2026-12-23

### Added
- **Releases are made by a gate, not by hand.** Every push runs the full test
  suite and `tests/smoke_release.py` on macOS, on Python 3.9 and the newest
  one: a real `install.sh` run in a throwaway HOME, the status line and every
  hook as `settings.json` calls them, every script run directly with its
  output checked, an update from 0.33.0 and from the
  latest tag with their own updaters, and eight releases broken on purpose that
  must leave the install unchanged. On `main`, when all of it passes and
  `VERSION` is higher than the latest tag, `.github/release.sh` tags and
  releases that commit. It is a prerelease, which no install looks at, until
  the archive GitHub serves has been compared with the commit. A failed gate
  releases nothing.
- **Your own rows and commands survive updates.** `statusline_local.py` in
  `~/.claude/scripts` adds rows under the quota line, and a command file that
  contains `claude-quota-gauge: keep` is left alone by the updater and by
  `install.sh`. See "Your own rows and commands" in the README.

### Changed
- **Updates come from the latest published release, not the head of `main`.**
  One archive instead of 28 requests. Before anything is replaced it must hold
  the version it claims and every script must compile on the Python in use.
  The replaced files are kept in `~/.claude/claude-quota-gauge-previous`, and
  are put back when the status line, the quota line or the workload gauge no
  longer runs or prints. Unreleased work on `main` is never installed or announced.
  Installs on 0.33.0 and older make this one update the old way: it replaces
  every shipped script and command, with any edits in them, and keeps no copy.
  From then on, keep your own rows in `statusline_local.py` and mark your own
  commands `claude-quota-gauge: keep`. `./install.sh` over 0.33.0 saves each
  file you changed as `.<date>.bak`.

### Fixed
- **An update slower than the hook's 8 second limit is no longer lost.** The
  hook was stopped partway, nothing was installed or said, and the next try
  was a day later. The check now runs in its own process and the next session
  is told when it finished late. A check that could not finish is tried again
  after an hour.
- **`usage-watch.py` alerts once per window.** One window's reset time could be
  recorded a fraction of a second apart, and each flip sent the alert again.
  A cache read while it was being written no longer stops the watcher.

## [0.33.0] - 2026-12-01

### Added
- **Free limit resets, shown small.** The usage page can offer a few free
  limit resets (a weekly one, some for a model's own pool), each with an
  expiry; no API carries them, so they are recorded at calibration time:
  `usage-calibrate-fable.py --reset "KIND,COUNT,EXPIRY[,NOTE]"` (repeatable;
  `--no-resets` for none, `--as-of` to date the reading). The % argument is
  now optional, and a call with only a % leaves the stored resets alone.
  They live in their own file (`usage-free-resets.json`), so the
  percentages are worked out exactly as before. The status line shows one
  token while any are left, `⟲4`, marked `⟲4!` (amber unless `NO_COLOR`)
  when one expires within 72 hours and `⟲4?` when the reading is over two
  weeks old; a reset past its expiry drops out on its own, and with none
  recorded nothing is shown. `--show-resets` prints the one-line summary
  (`Free resets: 4 (1 weekly, use by Thu 10 Dec 5:00 PM ET; 3 Fable, use by
  Tue 9 Mar 2027), as of Tue 1 Dec`), and `usage-statusline.py --json`
  carries it under `free_resets`. `/gauge-calibrate` reads the resets block
  while it is on the usage page. Twenty-one tests
  (`tests/test_free_resets.py`).

## [0.32.0] - 2026-11-02

### Added
- **The tracked model's weekly % is now the real number, read live.** Until
  now Fable's own weekly pool could only be estimated from local token
  counts against a hand-calibrated cap, because `rate_limits` never carries
  it; on 2 Nov 2026 that estimate read 109% while the account's real figure
  was 80%. `bin/usage-oauth-pull.py` now reads Anthropic's own usage
  endpoint (`/api/oauth/usage`, the call Claude Code's `/usage` screen
  makes) with the OAuth token Claude Code already holds, in-process and
  never stored, printed or logged, and writes only percentages, reset
  times and each scoped pool's share of the weekly budget to
  `usage-oauth.json`. The pull runs detached at most every five minutes,
  never on a render; a render reads the last file. While a reading is live
  (under 30 minutes old and inside its window) it is shown as-is, with
  `"source": "live"` in `--json`, no calibration needed and never stale.
  The old estimate remains the fallback (pull off, offline, no token, no
  pool for that model), and each live reading re-anchors it so the
  fallback starts from the truth. `CLAUDE_USAGE_OAUTH_PULL=0` turns the
  pull off; `CLAUDE_USAGE_LIVE_MAX_AGE_S` sets how old a reading may be.
  Fourteen tests (`tests/test_live_usage.py`), including a scrubbed copy of
  the real response shape (`tests/fixtures/oauth-usage-2026-11-02.json`).

### Changed
- **The resume command keeps its place on the right.** 0.31.1 had moved
  `↳ claude --resume <id>` to the start of the gauge row to stop the id
  being cut; Rajan wanted it on the right as before, so it is back there,
  and the cut is fixed at its cause instead (below).

### Fixed
- **Wide glyphs no longer push the row past the edge.** `visible_len()`
  counted the gauge row's `⚡` (and the hands-off row's `✋`) as one column
  when the terminal draws two, so `right_align()` padded one column too far
  per glyph and the terminal cut exactly that many characters off the end
  of the session id. Widths are now measured per glyph (East-Asian-wide
  glyphs two columns, combining marks and variation selectors none), and
  when a row still cannot fit, the gauge segment on the left gives way with
  an ellipsis and the id stays whole. Six tests in `tests/test_resume_row.py`.
- **A hands-off flag written with `minutes` instead of `until` is read, not
  dropped.** The CLI's own flag is `--minutes`, so a writer using that key
  in the file meant the same thing; the row now computes `until` from
  `since` (or the file's time). Reported by the Cobux session on 2 Nov.
- **`wire_settings.py` no longer writes over an earlier `settings.json.bak`.**
  When one exists, the new backup is dated instead.
- A stale test expectation (`tests/test_work_activity.py`) that failed when
  the suite ran inside a git repository.

## [0.31.1] - 2026-11-02

### Fixed
- **The resume command's id can no longer be cut off.** The row read
  `↳ claude --resume 069e0394-24a6-4ebd-af8a-49de2a6e3d…` on a terminal
  whose renderable width ran a few columns short of what the bar padded to,
  and a shortened id is useless to `--resume`. The command now leads its
  row and the workload segment right-aligns after it; Claude Code truncates
  an over-long row at its end, so only the segment's tail can ever be cut.
  Reported by Rajan on 2 Nov 2026 from a screenshot. Two tests
  (`tests/test_resume_row.py`) render the bar at 60 and 160 columns and
  check the full id starts the row.

## [0.31.0] - 2026-11-02

### Changed
- **The star ask goes to everyone, right away, in one line.** `install.sh`
  and the first session after an update now ask every user once, "Star
  claude-quota-gauge on GitHub? One keypress, and it is how the next person
  finds the gauge. [y/N]", instead of only the machines that already showed
  a GitHub account. Everything that made the 0.27.0 ask safe stays: only a
  yes stars (through the GitHub CLI when it is signed in, otherwise the
  repository page opens on the Star button), any other key is remembered as
  a no, nothing asks twice, a machine whose account already starred it is
  never asked, and no hook or status line ever asks. `/gauge-star` puts the
  same y/n first, with no preamble. The keychain is no longer consulted at
  all. Asked for by Rajan on 1 Nov 2026. 12 tests updated.

## [0.30.0] - 2026-11-02

Mon 2 Nov 2026.

### Added
- **The work row keeps itself current.** A bar that a session forgot to
  clear used to stay up for as long as the session kept working, so the
  row could name yesterday's job all day. Now a bar nobody touches expires:
  3 hours after its last `set`, `step`, `note` or `eta`
  (`CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS`, `0` turns it off), or, for a bar
  with an estimate, twice that estimate and never under 30 minutes. Any
  update brings it back at once; `status` says when and why it expired.
  `set`, `step`, `note`, `eta` and `clear` work exactly as before.
- **With no bar showing, the row names the current work by itself**, read
  at every redraw and marked `◌` (`~` in ASCII) so it is never taken for a
  bar a session set: the newest commit of the repo the session works in
  while it is under 2 hours old (`CLAUDE_USAGE_PROGRESS_COMMIT_HOURS`),
  else a long job this session has running that the gauge knows of (an
  ultracode run), else the activity row as before. While the session is in
  a turn, the activity row follows the label on the same line.
  `CLAUDE_USAGE_PROGRESS_DERIVED=0` turns the label off.
  - The repo is the one the session last edited a file in or ran a command
    in (`cd <dir>`, `git -C <dir>`), which the activity hook now records,
    else the working directory from the status line's payload.
  - Nothing keeps a label between redraws. The one cache holds a commit's
    time and subject under its hash, and HEAD is read from the repository's
    files every redraw, so a new commit, a set, a step, a clear or an
    expiry shows on the very next redraw. About 1.5 ms a redraw in a repo.

### Changed
- The other sessions' row leaves out a bar that has expired, and one whose
  session no running Claude Code holds (per Claude Code's registry of
  running sessions, when there is one).
- A bar untouched for 8 hours in a session still working no longer stays
  up with its quiet mark: it expires at 3 hours first. Raise
  `CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS` for the old behaviour.

Tests: `tests/test_self_updating_row.py` (30 tests): a stale bar hidden in
a busy session, a live bar shown, the estimate bound and its 30 minute
floor, the environment bound and `0`, `status` on an expired bar and a step
reviving it, a derived label with no bar (from the working directory, a
subfolder, the hook's recorded repo, an edit but not a read), a commit too
old, an ultracode job, a new commit and a clear showing on the next redraw,
the hash-keyed cache, ASCII, a narrow terminal, the full status line, and
an ended or expired session's bar leaving the other sessions' row. Three
earlier tests now stay inside the expiry bound where they test the 8 hour
rule or the 2 hour window, and `status --json` adds `expire_after_s`.

## [0.29.0] - 2026-10-31

Sat 31 Oct 2026.

### Added
- **Updates install everything, new hooks included.** The daily update
  already brought every new script; now it also wires any hook a release
  adds into `~/.claude/settings.json`, so nobody re-clones or runs a command
  to get a new feature. Installs from 0.27.0 and 0.28.0 get the automatic
  activity row this way: their updater downloads 0.29.0, and the first
  session after that wires the activity hook and says so. Hooks load at
  session start, so the row appears from the session after that.
  - One table of every hook, `bin/wire_settings.py`, used by both
    `install.sh` and the updater. It only adds: each hook once, nothing
    the person wrote is changed, a hook already wired under any path
    counts as present, and settings.json is saved to
    `settings.json.pre-<version>.bak` before the first change of each
    version. A hook the person takes out after it was wired stays out
    (recorded in `~/.claude/claude-quota-gauge-wiring.json`); running
    `./install.sh` puts everything back.
  - The session is told exactly what was wired, where the backup is, and
    when it takes effect.
  - `CLAUDE_QUOTA_GAUGE_AUTO_WIRE=0` keeps updates to scripts only;
    `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0` stays notify-only and wires nothing.
    Only hooks from this repository's own table are ever wired.

### Fixed
- The update check now reads `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE` and
  `CLAUDE_QUOTA_GAUGE_UPDATE_CHECK_HOURS` from
  `~/.claude/claude-quota-gauge.env` as well as the environment, as the
  config file describes.

Tests: `tests/test_auto_wire.py` (18 tests): each hook once, a second run
adding nothing, the person's hooks and settings untouched, the backup
written once, a broken or symlinked settings.json, a removed hook staying
out, the reconcile on an up-to-date install, wiring right after a download,
both opt-outs, and the message naming the hook.

## [0.28.0] - 2026-10-31

Sat 31 Oct 2026.

### Added
- **The progress line shows every session's work by itself.** Until now the
  third line appeared only after something ran `work-progress.py set` for
  the session, and on a fresh install nothing does, so the line stayed out
  of sight unless you asked a session for a bar. Now a session with no bar
  gets an automatic activity row while it works:
  `working · 12m 05s in · 48 calls · ▸ Bash ◐` (time since the turn's
  first tool call, tool calls so far, the tool running now or `last Edit`),
  in the same calm hue as a bar, with the same amber `⚠ quiet 21m` mark when
  nothing has moved, and `last turn · ✓ done in 44m · 71 calls` after the
  turn ends. It never shows a percentage or a time left. It appears once a
  turn has used tools for 20 seconds, keeps a finished turn of a minute or
  more for `CLAUDE_USAGE_PROGRESS_DONE_MIN`, hides under the same 8 hour
  rule as a bar, and gives way at once to a bar the session sets.
  - Recorded by `bin/work-activity-hook.py`, which `install.sh` adds async on
    `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`
    and `Stop`: standard library only, about 30 ms of its own off the
    critical path, never blocking a tool call, silent on any error, one
    small file per session under `~/.claude/scripts/` written atomically
    under a lock (parallel tool calls all count), removed with the
    session's other files once the session has ended.
  - `CLAUDE_USAGE_PROGRESS_AUTO=0` turns the row off and stops the hook
    from recording. `work-progress.py status` (and `/progress`) shows the
    activity row when no bar is set.
  - Upgrading: the daily auto-update brings the new scripts, and from
    0.29.0 it wires the hook as well; nothing to run.
- **Every session is told the bar exists.** The `SessionStart` hook adds one
  line saying how to put up a bar for a long task
  (`work-progress.py set "<task>" --steps "a,b,c" --eta 30m`, then `step`,
  then `clear`), so sessions set a real bar with named steps and an estimate
  on any machine, not only where a `CLAUDE.md` asks for it.
  `CLAUDE_USAGE_PROGRESS_HINT=0` leaves the line out.
- `docs/progress-demo.gif` gains three frames of the activity row, each on a
  light and a dark terminal.

### Fixed
- **Running `install.sh` again adds each hook once.** The check for an
  existing hook compared the whole command, so the fable-agent hook (whose
  command ends in `2>/dev/null || true`) was added again on every re-run. It
  now compares the script each command runs.

Tests: `tests/test_work_activity.py` (37 tests): the fresh-install shape, the
row in each state, a set bar winning, the switches, the hook under parallel
calls, out-of-order and oversized payloads, pruning, the session-start line,
and the installer wiring each hook once.

## [0.27.0] - 2026-10-21

Wed 21 Oct 2026.

### Fixed
- **Plugging in or unplugging shows at once.** The battery cell waited for
  the writer's next full sample, which takes several seconds and then sleeps
  for up to 8, so a charger plugged in did not show as charging for a while.
  The background writer now reads `pmset -g batt` every second on a thread of
  its own (it answers in about 10 ms) and rewrites the cache the moment the
  power source, the state or the level changes; the slow samplers keep their
  own cadence, and a redraw still only reads the cache. Measured on the
  owner's Mac, the real writer with every sampler real and only `pmset`'s
  answer flipped (8 flips at random moments each run): **0.26.0 took 9.1 s
  on average and 16.8 s at worst** for the cache to carry the new state;
  **0.27.0 takes 0.5 s on average and 1.0 s at worst**. The status line's
  own 2 second timer comes on top of either. Read live on the same Mac on
  its charger after the update, two level changes reached the cache 0.6 s
  and 0.8 s after `pmset` first reported them. A power-only rewrite keeps the
  sample's own time, so the stale mark still means what it says.
  - The writer read the keepalive's time from inside the file, and a read
    that landed between a render truncating it and writing it took the
    session for idle and quit. It now reads the file's modification time.
  - A writer leaves when its own file changes, so an update takes over
    within a few seconds instead of the old code running for as long as a
    session stays open. A writer from before 0.27.0 hands over by itself
    within 90 seconds of the update (it no longer sees renders it
    recognises), and the next redraw starts the new one.
- **The work progress row no longer vanishes or breaks.** Every way found,
  each with a test that fails on 0.26.0 and passes now
  (`tests/test_progress_hardening.py`, 33 tests):
  - *A shell without `CLAUDE_CODE_SESSION_ID`* could not set a bar.
    `work-progress.py` now takes the session from Claude Code's own registry
    of running sessions (`~/.claude/sessions/<pid>.json`) for the nearest
    Claude Code process above it.
  - *A session id that changes under a running session* (a cleared or
    resumed conversation) lost the bar. Each write records the Claude Code
    process; the status line keeps drawing a bar its process set under the
    earlier id, and the next command moves the bar to the new id.
  - *Untouched for 8 hours* hid the bar even while its session was still
    working. It now hides only when the session's transcript has gone quiet
    too; until then it stays up with its amber `quiet` mark.
  - *Any error* in the row was swallowed and the row silently disappeared.
    It now says why in a few words (`progress: this session's bar can't be
    read; /progress sets it again`, `progress: couldn't draw the bar
    (ValueError)`), and the rest of the status line draws as usual.
  - *Terminal width.* The label, the step name and the bar never shrank and
    wide characters counted as one column, so a long or Japanese label, or a
    narrow terminal, made the row wider than the terminal and it wrapped (18
    of the 124 recorded 0.22.1 rows in the test fixtures were wider than
    their terminal). Widths are now measured in terminal columns; past the
    note and the clock, the label, the step name and the bar shrink in turn,
    and a row still too wide is cut at the edge. Rows that fitted are drawn
    byte for byte as before.
  - *A newline, tab or escape code* in a label, step or note broke the row
    or reached the terminal; they are removed before drawing.
  - *A step name with a comma* could not be given; `set --step NAME`
    (repeated) takes any name.
  - *A terminal whose encoding could not carry a character* lost the whole
    status line to a `UnicodeEncodeError`; the character is now replaced.
  - Checked and held, with tests: a redraw racing a stream of writes always
    draws the bar (writes are a temporary file and a rename); an estimate
    whose time has passed reads `past estimate`, never a negative time; many
    commands from many sessions at once all count.
  - *Bars of sessions that had ended* stayed on disk for a week. They are
    now removed by the next command or session start once no running Claude
    Code holds the session and neither the bar nor its transcript has
    changed for 2 hours (`CLAUDE_USAGE_PROGRESS_PRUNE_HOURS`; 24 when Claude
    Code keeps no registry).

### Added
- **Other sessions' bars.** The bar stays one per session, and a session
  that never set one has none. Now every session also sees the bars other
  live sessions have up, on one compact row under its own:
  `other sessions  api migration · 50% · ~30m  │  data import · 20% · ~1h 30m`,
  newest first, at most three, hidden when there are none. A session counts
  as live while its bar was touched or its transcript written in the last 2
  hours. `CLAUDE_USAGE_PROGRESS_OTHERS` (count, `0` hides it) and
  `CLAUDE_USAGE_PROGRESS_OTHERS_HOURS` tune it. `docs/progress-demo.gif`
  gains a frame showing it on a light and a dark terminal.
- **A star, asked once** (`bin/gauge-star.py`, `/gauge-star`). If the
  machine already shows a GitHub account (the GitHub CLI's `hosts.yml`, a
  GitHub entry in git's config, a github.com keychain item's presence, or
  `gh auth status`), the gauge asks once: "If the gauge is useful, a star
  helps other people find it. Star rajanshxrma/claude-quota-gauge now?
  [y/N]". It asks at the end of `install.sh` in a terminal, in the session
  after an auto-update (the session is asked to put the question in a
  sentence), or on `/gauge-star`; never from the status line, never without
  someone to answer. It never stars without a yes, records that it asked
  whatever the answer, never asks again, and never asks an account that
  already starred it. 12 tests (`tests/test_star_ask.py`), on a real
  pseudo-terminal, with `gh` and `security` stubbed.

### Changed
- The README's version badge said 0.22.1; it reads the release again.

## [0.26.0] - 2026-10-13

### Changed
- **The 5.x models are priced as themselves.** `tokens-since.py` prices
  `claude-fable-5-1` ($10/$50), `claude-opus-5-5` ($4/$20),
  `claude-sonnet-5-5` ($2/$10) and `claude-haiku-5-5` ($0.10/$0.50) by their
  own list prices, and a cache read on them costs what the pricing page
  lists ($0.25, $0.20 and $0.10 per MTok) instead of a tenth of input. Until
  now every one of them fell back to Sonnet 5's row, so the weekly estimate
  drifted whenever the week's mix of models or cache reads moved. Sonnet 5's
  own row is $2/$10 (the scheduled rise to $3/$15 did not occur). Found by
  Ascent, Rajan's logbook routine, on 13 Oct 2026.

## [0.25.0] - 2026-10-06

### Added
- **Hands off the Mac.** A job that is about to drive the Mac's pointer or
  keyboard raises a flag (`~/.claude/hands-off.json`) and the status line
  draws it as its own first row, bold white on red, with what is running
  and about how long is left:
  `✋ HANDS OFF THE MAC — UI test is dragging across the app · about 4 min left`.
  A paused job says it is waiting for the Mac to be left alone instead.
  - `bin/hands-off-flag.py set / clear / status / run -- CMD`; from Python,
    `hands_off_set()` / `hands_off_clear()` in `usage_common.py`, or write
    the same JSON.
  - A flag whose owning pid has exited, or that is 30 minutes past its
    estimate, is ignored and removed on the next redraw, so a killed job
    never leaves it standing. It never blinks; `NO_COLOR` and
    `CLAUDE_USAGE_PROGRESS_ASCII=1` are honoured.
  - `work-progress.py status` shows the same row first.
  - Tests in `tests/test_hands_off.py`.

## [0.24.1] - 2026-09-28

### Changed
- **The battery cell is drawn with the same blocks as the progress bar**
  (`█▍░░ 35% 2:10`): filled cells, then the empty part in `░`. 0.24.0 drew
  thin walls around the cell; in Apple's Terminal the left wall merged with
  the fill and the right one stood apart from it. The ASCII form keeps its
  brackets. 25 tests.

## [0.24.0] - 2026-09-28

### Added
- **The battery, in the workload line.** On a Mac with a battery the line
  ends with a small cell: a glyph that fills with the level an eighth of a
  cell at a time, the percentage, and the time left. Green
  from 50%, yellow from 20%, red below; under 20% on battery the cell
  breathes between two reds at each redraw, and under 10% it carries `⚠`.
  While charging it shows `⚡` and the edge of the fill rises a step at each
  redraw; charged, or plugged in and held, it sits still and dimmed.
  - The level is read from `pmset -g batt` by the background writer with the
    rest of the sample, so a redraw never waits for it and needs no `sudo`.
  - **The writer eases on battery.** It samples every 5 seconds on battery and
    every 8 under 20% (every 3 on the charger, as before), so the gauge draws
    less from a battery that is running down. The stale mark allows for the
    longer interval.
  - The full-screen view (`workload-gauge.py`) has a `PWR` line with the same
    cell and the state in words.
  - A Mac without a battery shows no cell. `CLAUDE_USAGE_BATTERY=0` leaves it
    out, `CLAUDE_USAGE_PROGRESS_LIVE=0` holds it still,
    `CLAUDE_USAGE_PROGRESS_ASCII=1` draws it in ASCII, and `NO_COLOR` is
    honoured.
  - 24 tests (`tests/test_battery.py`): every form of the power report, the
    glyph's width at every level, the colours, the motion, and the intervals.

## [0.23.0] - 2026-09-28

### Changed
- **The status line redraws in milliseconds.** The tracked-model estimate
  used to count the week's transcripts inside every redraw, with a 5 second
  limit. At a real week's size (more than a gigabyte) the count needed
  longer, so each redraw took just over 5 seconds and then marked the
  estimate stale; Claude Code cancels a redraw still running when the next
  one is due, so while a session worked the status line rarely finished
  drawing at all. A redraw now reads the totals of the last finished count
  and returns: on the owner's machine one redraw went from 5,124 ms (median) and 5,135 ms (worst) to 65 ms and 80 ms (20 runs each; the new figures taken while an Xcode build ran, load average 23). Two smaller savings help: the quota line is drawn inside the status line's own process instead of a second interpreter, with the workload segment's process drawing beside it, and `usage_common.py` imports `hashlib` and `statistics` only where they are used.
  - **The count is incremental.** `tokens-since.py` keeps a record per
    transcript file (size, modification time, inode, the byte offset
    counted so far and the totals up to it) and reads only what was
    appended. A file that shrank, changed inode or was rewritten in place
    is counted again from zero; a vanished file drops out; a line still
    being written waits for the next count; a file last modified a day
    before the window began is not opened. The record and the totals are
    written by temporary file and rename, so several sessions counting at
    once leave a whole, consistent record. On the owner's machine the first
    count of the week went from 6.9 s to 1.6 s and a refresh takes 0.04 s,
    with identical totals.
  - **Counting happens in the background.** When the last finished count is
    more than 20 seconds old, the redraw starts one count detached, at low
    priority, under a lock file holding the counter's pid and start time (a
    lock older than 2 minutes is taken over), and does not wait for it.
  - **A late count is not staleness.** The estimate keeps projecting from
    the last finished count; the bar names its age (`counted 7m ago`) only
    past five minutes, since refreshes start every 20 seconds and finish in
    well under one, so anything younger is the normal rhythm. Before the
    first count of a new week finishes the row reads `counting…`. Real
    staleness keeps its meaning and its wording, and the anchor model, the
    calibration file and the hooks are unchanged. The `UserPromptSubmit`
    staleness hook reads the same totals, so it no longer counts on every
    prompt either; the background watcher still counts in its own run.
- **`install.sh` sets the status line's `refreshInterval` to 2 seconds**
  (was 60), and moves an existing install from our old 60 to 2; any other
  value is left alone. Measured cost per open session: about 77 ms of processor time per redraw (70 ms of wall time) times 30 redraws a minute, about 2.3 s a minute or roughly 4% of one core while the session sits idle.

### Added
- **The work progress row is live.** Everything on it shows only what
  really happened:
  - the clock counts seconds (`42m 07s in`);
  - the fill creeps through the step in progress in a second texture of the
    same colour (`▒`, `=` in ASCII mode), growing with the time spent on it
    against the measured pace, or else the stated estimate shared over the
    steps left; it stops at nine tenths of the step and never reaches the
    next step's mark, and the percentage and count still count finished
    steps only;
  - a pulse beside the step's name (`◐◓◑◒`, `|/-\` in ASCII mode) turns on
    every redraw while the session's transcript, one of its agents'
    transcripts or a file in its tasks folder was written in the last
    minute, and rests as `○` (`.`) otherwise;
  - the time left counts down with the clock, as before.
  When the terminal is narrow the note is trimmed first, then the seconds
  go, then the note, then the elapsed time. `CLAUDE_USAGE_PROGRESS_LIVE=0`
  draws the row exactly as 0.22.1 did.
- `CLAUDE_USAGE_SCAN_WAIT=1` makes a redraw count in place, for scripts that
  need the exact figure at that moment.
- `tests/test_live_progress.py`: 26 tests (140 in all): the incremental count (append, a line still being written, shrink, replaced file, new and vanished files, entries before the window, two counters at once, many rounds against a count from nothing, the lock), the redraw returning while a count runs and starting only one, a late count still projecting and naming its age past five minutes, the creep's cap across bar shapes, the pulse resting and moving, ASCII glyphs, the seconds going before the note, and the switch off drawing 0.22.1's row byte for byte against 124 rows recorded from 0.22.1.

### Fixed
- The manual-setup hint in `install.sh` named `usage-statusline.py` as the
  status line command; it now names `statusline.py`, the combined bar the
  installer itself sets.
- The README's table for the progress row still called the note dimmed;
  since 0.22.1 nothing on the row is dimmed.

## [0.22.1] - 2026-09-27

### Changed
- **The work progress row reads as one calm line.** The bar, the numbers
  and the note are drawn in a single hue with nothing dimmed, chosen to
  hold about 4.6:1 against both a white and a black background, so the row
  is as readable on a light terminal as on a dark one and the bar no longer
  draws the eye away from the text. The amber `quiet` mark and the green
  `done` are the only other colours.
  `CLAUDE_USAGE_PROGRESS_COLOR` picks the look: `calm` (the default),
  `plain` (the terminal's own text colour), `accent` (0.22.0's warm bar
  with dimmed details) or a 256-colour number;
  `CLAUDE_USAGE_PROGRESS_APPEARANCE=light|dark` selects calm's deeper or
  lighter tone. `NO_COLOR` still removes colour altogether.

### Added
- `docs/make_progress_demo.py` redraws `docs/progress-demo.gif` from the
  real renderer, every frame on a light and a dark terminal.
- 7 tests for the looks (114 in all): calm never dims, the appearance picks
  the tone, every look draws the same words, `NO_COLOR` wins over all.

## [0.22.0] - 2026-09-27

### Added
- **Work progress bar.** A session working through a long task can put a
  bar on its own status line row --
  `release 2.4 ████████░░░░░░░░ 50% · 2/4 ▸ test · 42m in · ~35m left · migrating fixtures`
  -- so progress and an approximate time left are visible without asking.
  `bin/work-progress.py` writes it (`set`, `step`/`done`, `bump`, `note`,
  `eta`, `clear`) and reads it back (`status`, `status --json`, `segment`);
  the new `/progress` command sets one up from inside a session or shows
  where it stands.
  - **Named steps** (`--steps "build,review,test,ship"`) that can finish in
    any order, so parallel lanes count correctly; the row names the step
    in progress next to `n/m`. `--total N` still makes plain counted steps.
  - **Time left blends the stated estimate with the measured pace.** Each
    step finished after the estimate moves weight from the estimate to the
    pace, and restating the estimate gives it full weight again. Shown as
    `~1h 20m left`, rounded to what an estimate can claim, never negative,
    `finishing` at the very end, `past estimate` when the stated time has
    passed before any step finished.
  - **Elapsed time, percent, and a quiet mark**: a yellow `⚠ quiet 25m`
    once nothing has updated the bar for `CLAUDE_USAGE_PROGRESS_QUIET_MIN`
    minutes (default 20, or `--quiet-min` per bar), so a stalled run shows.
  - **A finished bar turns green** with its total time (`✓ done in 1h 42m`)
    for `CLAUDE_USAGE_PROGRESS_DONE_MIN` minutes (30), then hides; a bar
    untouched for `CLAUDE_USAGE_PROGRESS_STALE_HOURS` (8) hides too.
  - **One bar per session.** `--session`, defaulting to the
    `CLAUDE_CODE_SESSION_ID` Claude Code sets in every session shell. State
    is `~/.claude/scripts/work-progress-<session>.json`, written atomically
    under a lock; files untouched for a week are pruned. A missing or
    unreadable file draws nothing, and a command with nothing to act on
    exits 0 so it never fails the command chain around it.
  - **Display.** Honours `NO_COLOR`; `CLAUDE_USAGE_PROGRESS_ASCII=1` or
    `--ascii` for terminals without block glyphs. The bar is a tenth of the
    terminal width (8-20 cells) unless `--width` or
    `CLAUDE_USAGE_PROGRESS_WIDTH` sets it, and the row trims its note
    rather than wrap.
- `statusline.py` draws the bar as a third line, only while this session
  has one. It's read in-process like the ultracode indicator: no extra
  process, and a session without a bar pays one file-existence check.
- A "Work progress bar" section in the README, with a demo GIF
  (`docs/progress-demo.gif`, drawn by the real renderer) and a `CLAUDE.md`
  snippet that has sessions keep the bar current on their own.
- `tests/test_work_progress.py`: 43 tests covering the time-left blend, the
  quiet mark, per-session isolation, corrupt state files, `NO_COLOR` and
  ASCII output, named steps, width fitting, the `status --json` shape,
  parallel step writes, and the status line row itself.

### Fixed
- **`VERSION` matches the release again.** It stayed at 0.20.1 through
  0.21.0, and the update check compares `VERSION`, so auto-updating
  installs never received 0.21.0's fixes. It now reads 0.22.0, which
  carries them along. The README's version badge was stale too (0.17.0)
  and is current again.

## [0.21.0] - 2026-09-19

### Fixed
- **A correction is now adopted exactly.** The tracked-model estimate was
  `local usage / cap`, and every calibration blended its freshly derived cap
  70/30 with the previous one, so a true reading barely moved the display:
  told 80%, the gauge kept showing 88-97%. The estimate is now anchored:
  `pct at calibration + growth since / cap`. A calibration sets the level
  exactly; the cap only sets how fast the number grows afterwards.
- **The slope is measured, not guessed.** When two real readings exist in
  the same weekly window at least five points apart, the cap comes from what
  the pool actually charged between them (bounded to 0.5-2x the single-read
  cap and averaged with it), instead of one reading divided by everything
  since the window opened. Local accounting misses off-CLI use, which is why
  the single-read cap wandered from read to read.
- **The corrected number shows at once.** Calibrating writes the true
  reading through to `usage-live.json`; before, the old figure stayed on
  screen until the next statusline render.

## [0.20.1] - 2026-09-06

### Fixed
- **A weekly boundary that has already passed is no longer taken verbatim as
  the current window's boundary.** `usage-live.json` is one file shared by
  every open session, but a statusline render is not proof of a fresh
  payload: Claude Code hands the command whatever `rate_limits` that session
  last received and re-renders on the refresh interval regardless, so a
  long-idle session keeps writing a `resets_at` from days ago. Found live
  (2026-09-06) with two sessions taking turns clobbering each other — one
  reporting a weekly boundary a full window stale and a 5h boundary 89 hours
  stale. Both `usage-calibrate-fable.py` and `fable_estimate()` trusted that
  value outright, which put `window_start` a whole week early. On the
  derivation side that summed an extra week of usage into `tokens_at_cal` and
  inflated the derived cap by the same ratio; on the read side it projected
  against a week-and-a-bit of tokens. A verified 91%-class read came back out
  of the gauge as 18%, and which session had written the cache last decided
  which of the two wrong numbers the bar showed. Both sites now advance a
  past boundary in 7-day steps to the real upcoming one — a no-op whenever
  the cached `resets_at` is current, which is the normal case.
- **A render can no longer regress the shared cache to an older window.**
  `regresses()` in `usage-statusline.py` skips the cache write (per pool) when
  this render's payload describes a strictly older window than the one already
  cached, so an idle session's stale numbers stop overwriting an active
  session's current ones every 60s. Same-window renders are still
  newest-wins, deliberately not a per-pct high-water mark: a mid-window limit
  boost can legitimately move a `used_percentage` down.
- **A calibration whose own `next_reset` predates its own `calibrated_at` now
  reports `stale`.** That shape is internally impossible — calibration always
  anchors to the *upcoming* boundary — and marks a file whose cap was derived
  over the wrong seven days. Reporting stale hands it to the existing
  auto-recalibration instead of projecting a confidently wrong percentage,
  which is the whole point of the flag.

### Added
- `tests/test_stale_window_anchor.py`: nine tests covering all three fixes,
  including the exact corrupt calibration file found on disk and a
  hand-computed cap that comes out doubled if `window_start` slips a week.

## [0.20.0] - 2026-08-29

Built against Claude Code 2.1.251, which added model-switch hook events, a
`prompt_cache` status-line object, and a `rate_limits.spend_limit` window.
Everything below degrades to a no-op on an older CLI (the events never
fire, the fields are simply absent).

### Added
- **Quota-aware model switches** (`bin/model-switch-hook.py`, wired to both
  `PreModelSwitch` and `PostModelSwitch` by `install.sh`). Before a switch
  applies, the hook annotates it with the real 5h/weekly % from the live
  cache, plus the tracked model's weekly estimate when the switch lands on
  it -- the numbers are in front of Claude at the exact moment the decision
  to move onto a scarcer pool is made. New opt-in
  `CLAUDE_USAGE_SWITCH_BLOCK_PCT` denies a switch onto the tracked model
  once its estimate is at or past that % (default 0 = annotate only).
- **Interactive tracked-model sessions now trigger recalibration.** The
  `PostModelSwitch` half marks the tracked model as freshly used whenever a
  session moves onto or off it, the same way an Agent dispatch with
  `model=<tracked>` already did. This closes the one gap the dispatch
  trigger couldn't see: a session running *on* Fable directly (`/model
  fable`, or a settings pin restored on resume) never dispatches an Agent
  for it, so its usage rode entirely on the blind max-age/drift backstop.
- **`cache:` segment on the bar** from the new per-session `prompt_cache`
  object: `cache: warm 91% (42m left)` while the cached prefix is inside
  its TTL, `cache: cold (~45k to rewarm)` once it isn't -- the one number
  that says how expensive the *next* prompt is, not just how much pool is
  left. Silent when the field is absent or caching was never observed.
  Deliberately not written to `usage-live.json` (that cache is shared
  across every open session; a warm/cold flag from another terminal would
  be misleading). `--json` carries it as `prompt_cache`.
- **`spend:` segment** for `rate_limits.spend_limit` (Claude apps gateway
  users with a spend limit): rendered, cached, and surfaced by the
  SessionStart hook exactly like the 5h/weekly windows, including the
  cached-fallback path. Cleared from the cache the moment `rate_limits`
  arrives without it, so it can't linger stale after its period resets.
  `--json` carries it as `spend_limit`.
- **Resume cost in the SessionStart context.** On a resumed session, the
  hook now reads the new `cache_invalidation_reason` /
  `re_cache_cost_tokens` / `re_cache_cost_usd` fields and adds one clause
  ("resumed with a cold prompt cache (model_switch): ~125k tokens re-cache
  on the next turn") -- silent on a fresh start or when the cache survived.

### Fixed
- **Ported two fixes that had only ever been applied to a local install
  (2026-08-24), never shipped here:** (1) the mid-session "tracked model
  went stale, recalibrate" nudge now fires only in sessions that have
  actually used the tracked model (`fable_mark_session_used` /
  `fable_session_has_used`), instead of interrupting every long-running
  session on the blind time/drift schedule; (2) `usage-calibrate-fable.py`
  no longer blends a carried-forward prior cap from an *earlier* window into
  a fresh calibration -- it now checks the cap was actually derived inside
  the current window, not merely labeled with it (a 430-cap carried forward
  got blended into a ~17 raw cap and made a real 14% report as 1.1%).

## [0.19.0] - 2026-08-10

### Added
- **The ultracode readiness verdict now weighs real observed per-run cost
  over the static per-pool default whenever enough history exists.**
  `ultracode-mark.py on` snapshots each pool's %/`resets_at` from the live
  cache at run start; `off` diffs against the cache again at run end and
  appends the measured delta to a new rolling history file
  (`ultracode-history.json`, capped at the most recent 20 runs) -- skipping
  any pool whose window rolled over mid-run, since the delta would then
  reflect the reset, not the run. `ultracode_readiness()` takes the median
  of the last few real deltas per pool (`ultracode_observed_cost()`,
  requires at least 3 samples) when one exists, falling back to the
  existing `CLAUDE_USAGE_UC_COST_*` env defaults exactly as before
  otherwise -- a fresh install or thin history behaves identically to
  0.18.1, and the estimate only gets more accurate as more runs get
  properly bracketed with on/off.
- **A `marginal` signal on the `"ok"` verdict flags a run that technically
  fits but leaves little to spare.** Additive to `"ok"`, never a new
  verdict value -- every existing `readiness["verdict"] == "ok"` check
  keeps working unchanged. Two triggers, one reason reported per pool:
  "thin" when the headroom that would remain after one more run falls
  under `CLAUDE_USAGE_UC_MARGIN` (default 10pts), and "reset_soon" when a
  pool that already has meaningful usage on it
  (`CLAUDE_USAGE_UC_RESET_SOON_PCT`, default 15pts) resets within
  `CLAUDE_USAGE_UC_RESET_SOON` (default 600s) -- an unused pool gains
  nothing from rolling over early, so it's never flagged just for that.
  Shows up as a parenthetical on the statusline (`uc: ok (week thin)`),
  the same dim styling on the workload line (no color escalation), and one
  extra sentence in the SessionStart hook context nudging toward weighing
  whether the run is worth it now vs waiting -- the gauge still can't see
  task size, so that part stays a judgment call, not a computed number.

## [0.18.1] - 2026-08-09

### Changed
- **A marker owned by a different session no longer shows up on this
  session's gauge or SessionStart context at all.** 0.18.0 introduced a dim
  "uc: ON elsewhere <n>m" statusline segment and an "another session has a
  run" hook line for the non-owning case, as a middle ground between fully
  hiding it and showing it as this session's own. Found live (2026-08-09):
  Rajan didn't want that middle ground -- a session's indicator should read
  as its own status, not a feed of what other sessions on the machine are
  doing. Both now fall through to the plain readiness/budget verdict for a
  non-owned marker, identical to the idle case. Nothing is actually hidden
  in the sense that matters: the real quota cost of another session's run
  still shows up honestly in the live readiness percentage, just not
  narrated as a separate cross-session event.

## [0.18.0] - 2026-08-09

### Fixed
- **The `uc:` active-run marker was machine-wide with no per-session
  ownership, so marking ultracode ON in one session made every other open
  session's gauge show "uc: ON" too** -- including a SessionStart hook line
  that told the *reading* session to run `ultracode-mark.py off` "if it has
  finished," even when that session had no way to know whether the run it
  didn't start was actually done. Found live (2026-08-09): Rajan had Fable
  set up standing ultracode auto-mode in one session and, separately,
  noticed a stale marker from an unrelated batch job showing as ON across
  unrelated sessions.

### Added
- **`ultracode-mark.py on` now tags the marker with the caller's own
  `CLAUDE_CODE_SESSION_ID` by default** (the Claude Code CLI sets this env
  var on every subprocess it spawns, so no explicit flag is needed).
  `ultracode_state()` compares that tag against the *reading* session's own
  id and returns a `mine` flag. The statusline (`fmt_ultracode`,
  `fmt_ultracode_styled`) and the SessionStart hook sentence
  (`ultracode_context`) now render differently depending on ownership: the
  owning session still gets the loud gradient "⚡ultracode ON" treatment and
  the "run off when done" instruction; every other session sees a dim
  "elsewhere" notice instead -- informational (shared quota really is being
  spent), but not addressed as an action for that session to take. A
  pre-existing marker with no session id (written before this version, or
  by a manual `on` without the env var present) can't be claimed by anyone
  and now renders as "elsewhere" everywhere rather than defaulting to
  "mine" for whichever session happens to read it first.
- **`ultracode-mark.py off` refuses to clear a marker owned by a different
  session** unless passed `--force`, so a session can no longer silently
  kill another session's still-live run just by following stale
  instructions. `status` now reports the resolved `mine` flag too.
- **Session-title chip color 135 (MediumPurple1) swapped for 141
  (MediumPurple2).** 135 only cleared WCAG contrast 5.90 against black
  text -- weakest of the eight palette entries by a wide margin (next-lowest
  was 7.05, gold/220 hits 14.97) -- measured from each entry's actual sRGB
  relative luminance rather than eyeballed. 141 sits at 7.73, same hue
  bucket, so distinguishability from the rest of `_TITLE_PALETTE` holds.

## [0.17.0] - 2026-08-09

### Changed
- **Update-check default flipped: auto-apply instead of announce-only.**
  `update-check-session-hook.py` now re-downloads and applies a newer
  `bin/*.py`/`commands/*.md` set automatically when found, for every
  install, with no config needed -- still always saying what it did in the
  injected context. Set `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0` to go back to
  the old notify-only behavior instead. Rationale: a fix shipped upstream
  (like the Fable calibration bug in 0.16.0) was reaching only installs
  that either had already opted in or that someone remembered to
  `git pull` by hand -- announce-only left every other existing clone
  drifting behind indefinitely with no path back to current short of
  noticing the heads-up and acting on it. This only takes effect for a
  clone once it has updated to 0.17.0 itself; on an announce-only install,
  the next notification still names the manual `git pull && ./install.sh`
  command needed to get there.

## [0.16.0] - 2026-08-08

### Added
- **Ultracode gauge: a `uc:` statusline segment for multi-agent Workflow
  runs.** Two states: `uc: ON <elapsed>` while a run is live (flipped by the
  new `bin/ultracode-mark.py on/off`, with a read-side TTL so a dead session
  can't leave the bar lying), and otherwise an affordability verdict —
  `uc: ok` when one typical run fits in every pool's remaining quota,
  `uc: wait <t> (<pool>)` naming the blocking pool and when it clears.
  Costs are rough per-pool estimates, env-tunable (`CLAUDE_USAGE_UC_*`).
  With the combined statusline the indicator sits at the end of the
  workload line next to the swap marker, an active run rendered in the
  same magenta→purple gradient Claude Code paints the `ultracode` keyword
  with (phase-shifted per render, so it shimmers); standalone
  `usage-statusline.py` keeps a plain segment on the quota line
  (`--no-uc-segment` suppresses it, which is what the wrapper passes).
- **SessionStart hook injects the same verdict**, so a session knows up
  front whether an orchestrated run is affordable; `--json` carries it all
  under a new `ultracode` key.
- **Opt-in auto-mode (`CLAUDE_USAGE_UC_AUTO=1`)**: the injected context also
  carries a standing, owner-granted authorization for a session to start a
  Workflow run on its own judgment — budget-gated, and always marked on the
  gauge while live. Off by default; setting the flag is the consent.

## [0.15.0] - 2026-08-06

### Added
- **A once-a-day update check.** `install.sh` now wires in
  `update-check-session-hook.py`, a SessionStart hook that compares your
  installed version against the repo's `VERSION` file and, by default,
  announces when a newer one is available (current version, available
  version, exact update command) -- never touching a file on disk unless
  you opt in with `CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=1`, in which case it
  re-downloads every `bin/*.py` and `commands/*.md` and applies the update
  automatically, still always announcing what it did. Built after finding,
  live, that a real bug fix (below) had already been sitting shipped
  locally on one install with no way for any other install to learn about
  it short of a manual re-clone. Fixed repo/branch, not configurable via
  env var, so a stray misconfiguration can never repoint it at an
  untrusted source. Fails silent on any network error -- an update check
  must never be the reason a session start hangs.

### Fixed
- **The Fable weekly-estimate calibration overwrote its derived cap
  outright on every calibration, instead of treating it as a noisy sample
  of a fixed underlying constant.** Found live (2026-08-06): recalibrating
  right after a Fable-model subagent dispatch counts the fresh local
  tokens before claude.ai's server-side % has caught up to reflect that
  same dispatch, so the raw sample systematically overshoots -- a 150->239
  cap swing (59%) was observed inside 17 minutes with three concurrent
  local sessions running Fable-backed skills, which showed up as the
  displayed % swinging from ~80% down to 56% with no real usage change.
  Now blends each new calibration with the prior same-window cap (70%
  prior / 30% new) instead of overwriting -- still converges to a genuinely
  changed cap (e.g. a plan upgrade) over a few calibrations, just can't be
  yanked there by one noisy sample.
- **Carried forward a zero-tracked-tokens guard from 2026-07-30 that had
  been fixed locally but never made it into this repo** (the same
  drift-gap `update-check-session-hook.py` above exists to close): a
  nonzero real % with zero locally-tracked tokens this window (real usage
  ran entirely off-CLI) no longer silently derives a degenerate `cap` of
  0.0.

## [0.14.2] - 2026-07-29

### Fixed
- **`right_align()` never got the `/dev/tty` fallback `right_align_solo()`
  already had.** Found live: a different open session rendered with the
  chip and resume falling back to a plain `left | right` join instead of
  true right-alignment, while newer sessions in the same terminal app
  looked correct — not a stale/old-session issue as it first appeared, but
  `COLUMNS` genuinely varying by render context (a background-monitored
  session's statusLine invocation doesn't necessarily get it passed the
  same way an actively-focused terminal's does). `right_align()` only ever
  checked the `COLUMNS` env var; `_tty_columns()` (added earlier the same
  day for `right_align_solo()`) never made it back into this function when
  the design settled on `right_align()` as primary. Now both share the same
  three-tier fallback: `COLUMNS` env var, then a direct `/dev/tty` query,
  then the plain `|` join as a last resort.

## [0.14.1] - 2026-07-29

### Changed
- **Session-title chip palette swaps out teal (44, DarkTurquoise) for
  goldenrod (172).** Claude Code's own native title chip renders in a
  fixed teal — a session whose per-session color hash landed on 44 would
  render as a near-literal visual duplicate of the native chip whenever
  both happened to be on screen at once, not just matching text. No
  runtime way to detect whether the native chip is actually visible at any
  given moment (it's an internal Ink component with no exposed state), so
  this is the only lever available: pick a palette with nothing close to
  teal in it.

## [0.14.0] - 2026-07-29

### Added
- **Optional session-title collision breaking.** Claude Code's own title
  generator can give two unrelated sessions the identical title (most
  commonly right after both ran the same slash command) — a real problem
  Rajan hit directly with several concurrent `/afk` sessions all showing
  "AFK pre-flight check", defeating the whole point of the chip. New
  `bin/title-collision-prompt-hook.py` (`UserPromptSubmit`, wired by
  `install.sh`) detects an exact title match against another
  currently-open session (`colliding_sessions()` in `usage_common.py`,
  using a new throttled `last_seen` field on the existing per-session title
  state) and, on a genuine collision, asks the live turn to write one
  factual sentence about that session's real work, then spend a single
  `Agent` dispatch with `model="fable"` to compress it into a short label —
  the only way to spend against the tracked Fable subscription pool rather
  than pay-per-token API credits, so this can't be a standalone background
  script. `bin/title-disambig-write.py` persists the result to
  `title-disambig-cache.json` (2-hour freshness window); the chip prefers a
  fresh cached label over the plain colliding title
  (`title_disambiguation()`), falling straight back to the plain title on
  any cache miss — a local file read either way, so this can't add latency
  or block a render regardless of whether Fable ever responds.

## [0.13.0] - 2026-07-29

### Changed
- **Session title chip and resume command settled onto two lines, both
  right-aligned via `right_align()`** — chip against the quota line, resume
  against the workload-gauge line. 0.11.0/0.12.0 tried the chip and/or
  resume on their own dedicated lines (three variations, same day, all live
  in production against real feedback); each one either broke
  right-alignment outright or left visible padding/gap that read as
  unwanted empty space. The root fix that made *any* of this reliable: real
  content has to start a line for space-padding after it to survive intact.

### Fixed
- **Root-caused why right-alignment on a line with nothing else on it kept
  failing**, traced into Claude Code's actual CLI source (not inferred):
  statusline output renders through an internal component tree, not a raw
  terminal. Every line gets `.trim()`'d before display — literal leading
  spaces on an otherwise-empty line never survive. Separately, a real
  stateful ANSI parser recognizes cursor-positioning codes (`\033[nG`) as
  legitimate control sequences and then silently drops them — only SGR
  color/style codes and OSC-8 hyperlinks make it through. Two different
  techniques for a *solo* right-aligned line (plain padding, then cursor
  positioning) both failed for these two independent, confirmed reasons.
  The fix that actually works: pair the chip/resume with real content already
  starting their line (as above) — `right_align()` never needed any special
  handling, since the padding it inserts always sits in the *middle* of a
  string with real content on both ends, never near either edge `.trim()`
  touches.
- `right_align_solo()` and its `_SOLO_ANCHOR` dim-dot prefix remain in
  `usage_common.py` as the documented fallback for a genuinely unavoidable
  solo line (a short non-whitespace anchor before the padding survives the
  trim same as real content would) — just unused by this composition now
  that neither the chip nor the resume line needs it.

## [0.12.0] - 2026-07-29

### Fixed
- **The resume line (and, as of this version, the title chip) could render
  flat left-aligned instead of right-aligned.** `right_align_solo()` relied
  entirely on Claude Code's `COLUMNS` env var, which turned out not to be
  reliably present on every render (likely background/timer-triggered
  renders vs. ones tied to a live keystroke) — found live. When missing, the
  old fallback was bare unpadded text, which reads as flat left-aligned for
  a line with nothing else on it to glue onto.

### Changed
- **`right_align_solo()` now self-anchors instead of depending solely on
  `COLUMNS`.** Three tiers: the true terminal edge when `COLUMNS` is
  actually available this render; failing that, self-anchor against the
  widest line this script already rendered this call (`anchor_width`,
  computed fresh from whatever lines succeeded — no terminal-width info
  needed at all, so it can't go stale the way `COLUMNS` did); bare text only
  as a last resort. `RIGHT_ALIGN_MARGIN` (the UI-border correction) applies
  only to the `COLUMNS` tier.
- **Session title chip moved to its own line**, right under the quota line —
  no longer sharing a row with the workload-gauge segment. Reads closer to
  how Claude Code's own native chip presents (prominent, right-aligned, on
  top), and puts the workload-gauge line physically between the chip and
  the resume command so "session topic" and "resume this session" are never
  adjacent rows. `title_chip()`'s `max_len` grew accordingly (was capped to
  leave room for the gauge segment sharing its line; that constraint is
  gone) and the chip is now bold.
- **Resume line is now dimmed and prefixed with `↳`** — `\033[2m↳ claude
  --resume <uuid>\033[0m` — marking it visually as a pointer/reference
  rather than a second title, for clearer separation from the chip above it.
- Bar is now 4 lines: quota, title chip, workload gauge, resume command.

## [0.11.0] - 2026-07-29

### Added
- **Session title chip.** A filled color block, right-aligned on the
  workload-gauge line, naming what the session is currently about (e.g.
  `cobux-2-0-defect-fixes`). Reproduces the chip Claude Code's own UI shows
  intermittently above the statusline, rendered here on every render
  instead. Costs nothing extra to compute: Claude Code already writes an
  AI-generated title into the session transcript as its task shifts
  (`{"type":"ai-title",...}`) — this tail-reads the last ~64KB of that file
  for the newest one rather than making any LLM call. Precedence matches
  the CLI's own: a hand-set custom title, then the AI title, then the first
  user prompt, then the bare session ID. Background color is a stable hash
  of the session ID (survives `--resume`), from an 8-color palette chosen
  for contrast in both light and dark themes and for distinguishability
  under red-green color-vision deficiency. When the title changes mid-session
  the chip carries a `▸` marker for 5 minutes so a shift that happened
  off-screen is still visible on return. New `session_title()`/`title_chip()`/
  `title_changed_recently()` in `usage_common.py`; state tracked in
  `session-title-state.json`.

### Changed
- Moved the session resume command off line 2 (the workload gauge line) to
  its own line 3, right-aligned with a new `right_align_solo()` — freeing
  line 2's right-hand slot for the title chip above.
- `fable_estimate()`'s two `tokens-since.py` subprocess calls now carry an
  explicit 5s timeout. Found live under real disk contention: an unbounded
  scan there could run long enough to blow past the *caller's* 10s
  subprocess timeout in `statusline.py`, which kills the whole
  `usage-statusline.py` process — dropping the entire quota line, not just
  the Fable segment. Bounding it here means a slow scan degrades to "stale"
  for that one segment instead of taking the rest of the bar down with it.

## [0.10.0] - 2026-07-27

### Added
- Event-driven recalibration for the tracked-model (e.g. Fable) weekly
  estimate: a new `PostToolUse` hook (`fable-agent-posttooluse-hook.py`,
  matcher `Agent`) fires the moment an Agent-tool call explicitly dispatches
  `model="fable"`, marking the estimate for an immediate recalibration on
  the very next prompt. This is a stronger, more targeted signal than the
  time/drift schedule that used to be the only trigger — it ties the
  refresh to *actual usage of the tracked model*, not a blind clock, so it
  no longer fires constantly regardless of whether that model was ever
  touched in a given session.

### Changed
- The time/drift schedule (`CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS` /
  `CLAUDE_USAGE_FABLE_DRIFT_THRESHOLD`) is now purely a backstop for tracked-
  model usage this CLI can never observe (claude.ai web/mobile), not the
  primary trigger. If most of your usage of the tracked model happens
  through this CLI, it's now safe to loosen these a lot — see the updated
  comments in `config/claude-quota-gauge.env.example`.
- `/gauge-calibrate` and both staleness hooks no longer announce the
  refreshed % in chat by default. A calibration triggered silently by a hook
  (session start, mid-session staleness, or the new event-driven trigger)
  now just writes the file with no chat output — the number is only
  reported when a user explicitly runs `/gauge-calibrate` themselves or asks
  a usage question in that conversation. Fixes a real annoyance: previously
  every recalibration, however triggered, interrupted the conversation to
  report a number nobody asked for in that moment.
- `install.sh` now also wires the new `PostToolUse` hook on a fresh install.

## [0.9.7] - 2026-07-15

### Changed
- Moved the session resume command from line 1 to line 2 (the workload gauge
  line), right-aligned. It used to trail line 1 as a bare `session: <id>`,
  but showing the full `claude --resume <uuid>` there (rather than a bare id
  the reader had to reassemble the command around) made an already-dense
  line worse — line 1 already carries model + three usage windows, while
  line 2 usually has slack to spare. `right_align()` now measures
  ANSI-stripped visible width (see `visible_len()` in `usage_common.py`) so
  it still lands flush against the terminal edge even though the workload
  segment is colored, unlike the plain-text line 1 it was originally written
  for.
- Re-recorded the hero and `/pending` GIFs to match — both used to show the
  bare session id trailing line 1.

## [0.9.6] - 2026-07-14

### Changed
- Re-recorded the hero GIF again -- 0.9.5's fix (wrapping the statusline at `|`
  boundaries with a bigger font) traded the old tiny-strip problem for a
  cramped, ugly 4-line wrap. Reverted to the tool's real unwrapped 2-line
  layout (matching how the statusline actually renders) and stretched it into
  a short two-beat recording -- holds on an I/O-bound moment, then updates in
  place to a compute-bound one -- so it also demonstrates the workload gauge's
  two states instead of sitting on one static frame.

## [0.9.5] - 2026-07-14

### Changed
- Re-recorded the statusline GIFs (hero + `/pending`) larger and more legible.
  The long single-line statusline was shrinking to tiny text on GitHub; they
  now wrap it at `|` boundaries (full session id kept) with a bigger font and a
  terminal frame, so the text renders crisp instead of as a thin wide strip.

## [0.9.4] - 2026-07-14

### Changed
- Refreshed the hero GIF: it now shows the real combined statusline — model +
  effort, the 5h / weekly / Fable %, the pending count and session id, with the
  workload gauge line (compute / io / ram) beneath it. The old one predated the
  workload gauge.
- Added a `/pending` narrative GIF (`docs/pending-demo.gif`) to the PENDING.md
  section: parking a thought bumps the statusline's count from 5 to 6 on the
  next render.

## [0.9.3] - 2026-07-14

### Added
- A demo GIF of the full-screen workload gauge (`docs/workload-demo.gif`) in
  the workload section — both gauges, the verdict, the CPU/GPU/RAM breakdown,
  and the top processes, updating live.
- `--watch N` caps the live view at N refreshes then exits (handy for scripted
  recordings); `--watch` alone still loops until Ctrl-C.
- The gauge honors `CLICOLOR_FORCE=1` to keep color through a pipe (the
  standard env `ls`/`grep` use), so a recorder capturing the piped output still
  gets the colored view.

## [0.9.2] - 2026-07-14

### Added
- The workload bar now shows an always-on `ram` gauge next to `compute`/`io` —
  memory pressure as used % (`100 − free`), colored the same way (green <50,
  yellow <80, red 80+). The `⚠swap` marker still fires separately once RAM is
  actually the bottleneck; the gauge just means you no longer have to wait for
  the warning to see memory state.

## [0.9.1] - 2026-07-14

### Fixed
- The Fable weekly estimate no longer false-goes-stale on ordinary CLI use.
  The drift tripwire compared `abs(aggregate_moved − what_local_explains)`,
  but ordinary local usage grows the "explained" term while the coarse integer
  aggregate % lags behind — so `abs(0 − 4.8)` tripped stale constantly. It now
  trips only when the aggregate rises *more* than local usage explains (the
  real off-CLI-usage signal); the cap-age ceiling still backstops slow hidden
  drift, so nothing genuine slips through.

### Added
- Staleness escalation: once a stale episode outlives one grace window (one
  cap-age), the bar switches from the calm `refreshes next msg` to an explicit
  `stale Nh — /gauge-calibrate`, since the auto-heal nudge can be missed by a
  busy session. Tracks the episode against the calibration's own identity so a
  fresh calibration resets the clock.

### Changed
- The workload gauge bar spells `comp` out to `compute` for newcomers (the
  `io` gauge keeps its short name). Added a README section on how to read the
  bar (glyphs, the two gauges, colors, the `⚠swap` marker).
- The `resetting…` state now uses the same ellipsis character as
  `refreshing…` — they mark two different states (a window that actually
  crossed its reset boundary vs. a cached number awaiting a live read), but
  they now read as one consistent style.

## [0.9.0] - 2026-07-13

### Added
- A workload gauge on the bar's second line: tells an I/O-bound session apart
  from a compute-bound one (`⇄ parallelize` vs `⚙ serialize·GPU/CPU`), so you
  know whether to stack jobs or run them one at a time. Two independent gauges
  (compute = the dominant CPU/GPU peg; I/O = disk+network saturation) rather
  than a faked single `iowait%` macOS doesn't expose, plus a `⚠swap` marker
  when RAM is the real bottleneck. Live GPU utilization reads from `ioreg`, no
  `sudo`. Full-screen `workload-gauge.py` / `--watch` also shows the CPU/GPU/RAM
  breakdown and the top processes eating the machine.
- The render never samples (a sample costs ~1s): it reads a cache a background
  writer keeps fresh every ~3s and that self-exits when no session is watching,
  so the bar stays instant and the number stays current. A dead writer surfaces
  as `⚠ stale`, never a confident old number.

### Changed
- The statusline command is now `statusline.py`, a thin wrapper that forwards
  the stdin payload to `usage-statusline.py` (the quota line, unchanged) and
  appends the workload line. `install.sh` upgrades pre-0.9.0 installs pointing
  at `usage-statusline.py` in place.

## [0.8.6] - 2026-07-11

### Changed
- The stale marker gained its exclamation mark: `(refreshes next msg!)` —
  reads as reassurance rather than a status report.

## [0.8.5] - 2026-07-11

### Changed
- The stale tracked-model row's marker is now `(refreshes next msg)`
  instead of the generic `(refreshing…)`. The passive wording read like
  something worth waiting for, when the actual trigger is the user's own
  next message (that's when the hook nudge fires and the recalibration
  runs) — naming the trigger tells them to just keep working. The
  5-hour/weekly rows keep `(refreshing…)`: their cached-fallback state is
  a different mechanism that resolves on its own. `fmt_window()` gains an
  optional `note` parameter for caller-specific cached-state wording.

## [0.8.4] - 2026-07-11

### Changed
- **The statusline no longer shows `stale, run /gauge-calibrate` when a
  last known % exists.** That alarm text dates from when recalibration was
  a manual chore the bar needed to assign the user; since 0.8.1 the
  SessionStart and UserPromptSubmit hooks make staleness Claude's job to
  fix (typically within one prompt), so the alarm was noise for a window
  that self-heals. A stale tracked-model estimate now renders as the last
  known % with the same `(refreshing…)` marker the 5h/weekly numbers
  already use while awaiting fresh data. The cached % is kept through the
  stale window rather than popped (the hooks key off the `fable_stale`
  flag, not the % fields, and the watcher's threshold checks are better
  off with a slightly-old number than none). The explicit command text
  remains only for the no-cached-number-at-all case.

## [0.8.3] - 2026-07-11

### Changed
- **The drift tripwire now measures *unexplained* aggregate movement, not
  raw aggregate movement.** The v0.8.0 tripwire compared the real
  weekly-all-models % against its value at calibration with a flat 5-point
  threshold — but that conflated movement from ordinary CLI usage (fully
  visible to the local projection, proves nothing) with movement from usage
  the projection can't see (the entire point). A threshold loose enough to
  not false-alarm on a heavy CLI day was too loose to catch hidden drift
  quickly: with the aggregate pool measuring ~6x the tracked model's pool
  on the account this was built against, 5 aggregate points could conceal
  ~30 tracked-model points of drift — which is exactly how the original
  16%-shown/40%-real incident fit under it. The tripwire now subtracts the
  aggregate movement local usage accounts for (via an aggregate-pool cap
  estimated at calibration from the same snapshot — `local_total_at_cal`
  recorded by `usage-calibrate-fable.py`) and trips on the remainder, so
  the default threshold drops from 5 points to 2. Calibration files from
  0.8.0–0.8.2 (without the new field) fall back to the old raw-diff check
  at the old threshold until one recalibration upgrades them.

## [0.8.2] - 2026-07-11

### Fixed
- **The two config knobs added in 0.8.0 were silently dead via the config
  file.** `CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS` and
  `CLAUDE_USAGE_FABLE_DRIFT_THRESHOLD` were read from the environment at
  module import time in `usage_common.py` — but every consumer script
  imports that module *first* and calls `load_env_file()` *after*, so the
  defaults were baked in before `~/.claude/claude-quota-gauge.env`'s
  overrides ever landed. Both are now read lazily inside `fable_estimate()`
  itself, matching the read-after-load ordering the pre-existing config
  vars (e.g. `CLAUDE_USAGE_ALERT_THRESHOLD`) already follow. Defaults were
  unaffected; only non-default overrides via the config file were being
  ignored.

## [0.8.1] - 2026-07-11

### Added
- **Mid-session self-heal for tracked-model staleness.** The `SessionStart`
  auto-recalibration nudge (shipped in v0.3.0) only fires once, at a
  session's own launch — a long-running session that crosses the v0.8.0
  staleness threshold (`CAP_MAX_AGE` or the drift tripwire) partway through
  had no way to self-heal until a new session happened to start. New
  `UserPromptSubmit` hook `bin/fable-stale-prompt-hook.py` re-checks on
  every prompt, so the very next message after it goes stale mid-session
  triggers the same "recalibrate now, no need to ask" nudge — same shape as
  the existing UI-theme-drift detector, which solves the identical
  "mid-session, not just at launch" problem for that unrelated staleness.
  New `fable_stale_to_announce()` in `usage_common.py` dedups per session
  against the calibration's own identity (mirroring
  `theme_drift_to_announce()`), so a given stale episode is announced once,
  not spammed every message, and re-arms cleanly once a fresh calibration
  lands. Backed by a new small state file, `fable-stale-state.json`, pruned
  the same way as the existing `theme-state.json`.

## [0.8.0] - 2026-07-11

### Fixed
- **The tracked-model (Fable) weekly estimate could be badly wrong while
  reporting itself perfectly healthy.** It showed 16% used when the real
  `claude.ai/settings/usage` page read 40% — a 24-point silent miss. Root
  cause: the estimate has always been projected entirely from local Claude
  Code transcript tokens (`tokens-since.py`), which is structurally blind to
  that model's usage through claude.ai web, mobile, or another machine. It
  tracked closely early on only because virtually all of that usage
  happened to be CLI-only at the time; as usage elsewhere grew, drift was
  inevitable and had no way to surface itself — `CAP_MAX_AGE` was 14 days,
  and nothing compared the projection against any other real signal in
  between.
- Two independent fixes, both in `fable_estimate()`: `CAP_MAX_AGE` tightened
  from 14 days to `CLAUDE_USAGE_FABLE_MAX_CAL_AGE_HOURS` (default 12h), and
  a new fast tripwire — `usage-calibrate-fable.py` now also records the
  real, free aggregate weekly % (`seven_day_pct_at_cal`) at calibration
  time; every later read compares it against the current real aggregate and
  reports stale immediately if it's moved more than
  `CLAUDE_USAGE_FABLE_DRIFT_THRESHOLD` points (default 5) — a fast signal
  that account-wide usage moved in a way the local-only projection may not
  have caught. The existing SessionStart auto-recalibration nudge
  (`usage-session-hook.py`, shipped since v0.3.0) already tells the next
  session to recalibrate immediately whenever the estimate is stale — this
  fix is what makes that mechanism actually fire when it should.

### Changed
- Renamed `/gauge-cali-fable` → `/gauge-calibrate`. The tool already
  generalizes over `CLAUDE_USAGE_TRACK_MODEL`; Fable is just today's only
  model with a hidden separate weekly pool, so the command name was
  needlessly narrow. Internal identifiers (`usage-calibrate-fable.py`,
  `fable_estimate()`, `fable_*` cache keys) are unchanged — only the
  command file and user-facing strings moved.

## [0.7.0] - 2026-07-10

### Fixed
- **The statusline could show a blank usage gap with zero explanation on a
  fresh install.** The `usage: unavailable` fallback (including the
  helpful `Claude Code X < 2.1.80` message) was gated on `if not parts`,
  but the model segment added in 0.4.0 is always present — so that
  condition could never be true. Result: a machine with no `rate_limits`
  yet and no prior cache (every fresh install's first render, and every
  render on Claude Code < 2.1.80) showed only the model and the
  right-aligned session id, with nothing in between and no indication why.
  The fallback now tracks its own segments independently of the model
  segment, so it's reachable again.

### Added
- `install.sh` now checks `claude --version` and warns if it's older than
  2.1.80, so the real requirement is learned at install time rather than
  inferred from an incomplete bar.
- `install.sh` scaffolds `~/.claude/claude-quota-gauge.env` from the
  example file if no config exists yet, so every optional variable is
  discoverable in one place immediately after install.
- `install.sh` now explains the `pending: N` feature in full and asks
  whether to set up a starter `PENDING.md` — still off by default, but no
  longer silently invisible to a first-time installer who never reads the
  README section for it.
- Clearer post-install summary: states plainly what shows up immediately
  (the two real numbers), what's optional and how to turn each on (Fable
  tracking, pending, the background watcher, theme-drift detection), and
  where the config lives.

### Changed
- The optional config file is renamed from `usage-calibrator.env` to
  `claude-quota-gauge.env` (matching the project name) — both the example
  in `config/` and the default path `load_env_file()` reads. Fully
  backward compatible: if the new file doesn't exist, `load_env_file()`
  falls back to the old filename automatically, so upgrading the scripts
  alone never breaks an existing setup.

## [0.6.0] - 2026-07-10

### Added
- The statusline now trails with the current session's own full
  `session_id`, read from the same stdin payload as the model/effort
  label. Copying it lets a session running up against a usage limit be
  resumed in a fresh terminal window with `claude --resume <id>` — the
  full UUID, not a shortened prefix, since that's the only form
  `--resume` accepts.
- Optional (`CLAUDE_USAGE_THEME_WATCH=1`, macOS only) background detection
  of UI theme staleness: Claude Code's theme resolves once at session
  launch and is never hot-reloaded, so a long-open session silently drifts
  from the OS light/dark appearance with `/config theme=auto` as the only
  fix. A new `UserPromptSubmit` hook (`bin/theme-watch-prompt-hook.py`,
  wired by `install.sh`) flags a real drift to Claude in the background —
  never in the visible statusline bar — the first time it's noticed, so
  it can be surfaced unprompted instead of sitting silently stale.

### Changed
- The cached-fallback tail (shown briefly at session start, before the
  first real `rate_limits` payload lands) now reads `(refreshing…)`
  instead of `(cached, auto-updates shortly)` — plainer wording, and
  short enough on both the 5h and weekly rows that the new `session_id`
  segment no longer gets truncated off the end of the bar.

## [0.5.1] - 2026-07-10

### Fixed
- The `opusplan→` model tag no longer renders impossible combinations like
  `opusplan→Fable 5`. The tag was applied whenever the `model` setting on
  disk said `opusplan`, without checking whether the live model was one
  opusplan can actually produce — so a session-level `/model` override to
  any other model still got tagged. The prefix now only appears when the
  payload's live model is Opus or Sonnet, the two sub-models opusplan
  alternates between. (An override to Opus or Sonnet themselves is
  indistinguishable from opusplan in the payload, so the tag can still
  show in that narrow case.)

## [0.5.0] - 2026-07-10

### Changed
- Fable (or whatever `CLAUDE_USAGE_TRACK_MODEL` is set to) weekly tracking
  switched from a ratio-scaling model to an absolute weekly-cap model. The
  old model remembered a calibrated `%` and re-scaled it on every read by
  the ratio of local token deltas (`pct = cal_pct * tokens_now /
  tokens_at_cal`) — accurate right after a calibration, but drifting
  between them with no ground truth, and needing a tight staleness ceiling
  to bound how far that drift could go unnoticed. The new model derives a
  weekly `$` cap once from a real, non-zero read (`cap = tokens_at_cal /
  (pct/100)`), then projects live local usage against that fixed cap on
  every statusline render — the number moves in near-real-time as usage
  accrues, the same way the two real `rate_limits` numbers do, without
  needing a fresh calibration to move at all.
- The weekly window now advances itself at the real reset boundary with no
  browser read needed: it prefers `rate_limits.seven_day.resets_at`
  (ground truth — the tracked model's pool resets in lockstep with the
  all-models weekly) when available, else steps forward in 7-day
  increments from the last known boundary. The projection naturally reads
  ~0% right after a rollover instead of requiring a fresh calibration to
  notice one happened.
- Staleness ceiling relaxed from a hard 6 hours (`FABLE_MAX_CAL_AGE`) to a
  ~14-day cap-re-verification window (`CAP_MAX_AGE`), since the cap itself
  is slow-moving (Anthropic's weekly limit rarely changes) unlike the old
  model's moving anchor, which needed frequent re-anchoring to stay
  trustworthy. Added an explicit projection ceiling (~120%): if local usage
  projects past that against the cap, it's reported stale rather than a
  number nobody would believe, since that's a sign the cap itself has
  drifted from reality.
- A calibration read of exactly 0% can't derive a cap (nothing used yet to
  calibrate a denominator against) — it now updates the window/reset
  bookkeeping but deliberately keeps whatever cap is already on file,
  instead of discarding a good cap just because one particular read landed
  at zero.
- Before any cap has ever been derived (fresh install, or every read so
  far has landed at 0%), the statusline no longer shows an alarming
  `fable: stale, run /gauge-cali-fable` message. It shows the honest
  number instead — `0%`, since that's the only way a cap couldn't be
  derived — the same graceful-fallback principle the 5-hour/weekly-all
  numbers already use (v0.3.2: fall back to a known real number instead of
  an "unavailable" message whenever one is available). But only for as
  long as `0%` stays true: the moment local transcripts show tracked-model
  usage beyond what was on file at that 0% read, there's nothing to
  project it against, so it reports stale — which triggers the standard
  auto-recalibration, and that first non-zero read derives the cap and
  makes the number fully live from then on. Without that guard, the
  friendly `0%` would sit frozen while real usage climbed — the same
  freeze bug this release kills, in friendlier clothes. `stale` otherwise
  remains reserved for genuine drift risk once a cap *does* exist: too old
  to trust, or a live projection so far past it that the cap itself looks
  wrong. Relaxing those the same way would have resurrected the exact
  silent-drift bug (showing 99% when the real number was 0%) v0.4.1 was
  built to catch, so they still report staleness plainly.

### Added
- `usage-watch.py` now appends each distinct cached snapshot to a
  persistent history log (`~/.claude/usage-history.jsonl`), piggybacking on
  its existing 15-minute launchd cadence rather than adding a second
  scheduled job.
- `usage-watch.py` now also fires a native notification when the tracked
  model's estimate itself goes stale (not just threshold crossings),
  deduped per calibration so it renotifies once per stale state and again
  after the next recalibration — this closes a real gap where a stale
  estimate could sit silently for hours with no session open to notice via
  the statusline.

### Fixed
- Calibrating at exactly 0% used to freeze the Fable estimate at 0% for
  the rest of the week: the old ratio model multiplied by the calibrated
  `%`, so a `0` anchor could never project any growth as usage
  accrued — the opposite of what a live estimate should do. The absolute-
  cap model has no such freeze; it isn't built on `pct` as a live
  multiplier, only as provenance for how the cap was derived.
- The calibration JSON gains `cap` / `cap_derived_at` fields; `pct` is now
  kept purely as a record of the last real read, not used as a live
  multiplier. If anything downstream reads the old ratio-model assumption
  (that `pct` alone determines the live number), that's why it changed.

## [0.4.0] - 2026-07-09

### Added
- The statusline now leads with the current session's own active model and
  reasoning effort (e.g. `opusplan→Sonnet 5 (high)`, `Fable 5 (xhigh/fast)`),
  read from the `model`, `effort`, and `fast_mode` fields Claude Code already
  includes in the statusLine stdin payload. New `fmt_model()` /
  `resolve_configured_model()` helpers in `usage_common.py`. Since Claude
  Code invokes the statusline command separately per open session, this
  works out of the box across multiple concurrent terminals/tabs each on a
  different model or effort level, with no extra bookkeeping.

## [0.3.3] - 2026-07-08

### Fixed
- The countdown to a window's reset had two blind spots that both read as
  "is this hung?": (1) the last minute before a reset showed a frozen
  `0h 0m` instead of a visibly ticking countdown, and (2) the moment a
  window's `resets_at` passed — whether from live `rate_limits` or the
  0.3.2 cached fallback — nothing distinguished "actively resetting right
  now" from a stale number sitting there indefinitely. Sub-2-minute
  countdowns now show seconds (`resets 42s`), and any window past its
  reset boundary shows an explicit `resetting... (was 18%)` state instead
  of a countdown stuck on `now`. Applies to the statusline, the
  SessionStart context line, and the per-model weekly row alike (new
  shared `fmt_window()` helper in `usage_common.py`).

## [0.3.2] - 2026-07-08

### Fixed
- The statusline showed a bare `usage: unavailable` on renders where
  `rate_limits` was momentarily empty — typically the very first render of
  a new session, before Claude Code's first API turn populates it — even
  though the last real numbers were sitting right there in the cache file.
  Now falls back to the last cached `5h`/`week` percentages (labeled
  `(cached)`) whenever `rate_limits` is empty but a prior cache exists;
  only falls through to `unavailable` when there's truly no cache yet
  (e.g. a fresh install's very first run).

## [0.3.1] - 2026-07-08

### Changed
- Dropped the `(est.)` label 0.3.0 attached to the per-model weekly figure
  everywhere it appeared (statusline, SessionStart context, watcher
  notifications) — rajan's explicit call, based on this figure tracking
  real numbers closely (his stated tolerance: within ~1%) across the time
  it ran as the tool's only mechanism, before `rate_limits` existed. It's
  now shown the same way as the two real numbers. The staleness check is
  unchanged and still reports itself explicitly (`fable: stale, run
  /gauge-cali-fable`) rather than showing a number scaled against an
  already-ended window — that's a genuine failure mode, not a confidence
  question, so it still speaks up.

## [0.3.0] - 2026-07-08

### Added
- Brought back an optional, clearly-labeled weekly estimate for one model
  (default: Fable) that Anthropic's real `rate_limits` field doesn't break
  out — 0.2.0 dropped this entirely rather than let it look like real data.
  It's the same cost-weighted local estimate the tool used to run on for
  everything, now scoped to just this one gap and anchored to Claude Code's
  real reported reset time (`usage-calibrate-fable.py`, `tokens-since.py`
  restored, `fable_estimate()` in `usage_common.py`). Always shown as
  `(est.)` in the statusline, reported as stale rather than silently wrong
  once the weekly window rolls over, and flagged as an estimate everywhere
  it's relayed (SessionStart context, watcher notifications). New
  `/gauge-cali-fable` command and `CLAUDE_USAGE_TRACK_MODEL` config var.

## [0.2.1] - 2026-07-08

### Fixed
- The "unavailable" statusline message asserted `needs Claude Code >=2.1.80`
  whenever `rate_limits` was missing from the payload, even when the running
  version was current — an empty `rate_limits` can also mean no API response
  has landed yet this session, not an outdated CLI. It now reads the
  payload's own `version` field and only names the version as the cause when
  that's actually verified; otherwise it reports "unavailable" with no
  unverified blame attached.

## [0.2.0] - 2026-07-07

### Changed
- **Replaced the entire cost-weighted local estimate and manual calibration
  mechanism** with Claude Code's own `rate_limits` field, which the
  statusline command has been fed on stdin since Claude Code v2.1.80. Every
  number shown is now the real Anthropic-reported percentage, not an
  estimate — no browser scraping, no stored credentials, no anchor to drift
  between calibrations.
- `SessionStart` hook now just relays the last real numbers the statusline
  cached, instead of self-recalibrating via the browser tool — there's
  nothing left to calibrate.
- README demo swapped from a static SVG to an animated recording of a real
  session — `/pending` parking an item, and the next session's snapshot
  picking up the new count.

### Removed
- `/usage-recalibrate` (and its later rename, `/gauge-cali`) — recalibration
  no longer exists as a concept.
- The `ccusage` dependency, `tokens-since.py`, `usage-calibrate.py`, and
  `usage-calibration.json` — the whole cost-weighting/anchor pipeline.
- The per-model tracked weekly % (e.g. "week fable: 94%") — Anthropic
  doesn't expose that breakdown through `rate_limits` or anywhere else, so
  it's gone rather than kept as a guess. Only the two real, verifiable
  numbers (5-hour, weekly all-models) are shown.
- `CLAUDE_USAGE_TRACK_MODEL`, `CLAUDE_USAGE_RESET_DAY`, `CLAUDE_USAGE_RESET_HOUR`,
  `CLAUDE_USAGE_RESET_TZ`, `CCUSAGE` config variables — no longer meaningful
  now that reset times come from `rate_limits` directly.

## [0.1.0] - 2026-07-07

### Added
- Cost-weighted local estimator for Claude Max quota usage — reads session
  transcripts, weights by real per-model dollar cost, anchors to the real %
  from `claude.ai/settings/usage`, and scales linearly between calibrations.
- `SessionStart` hook that injects the current estimate into every new
  Claude Code session automatically.
- `/usage-recalibrate` command to refresh the anchor via the browser tool.
- `/pending` command to append parked items to `PENDING.md` from inside a
  session, following the newest-on-top convention.
- Optional `launchd` background watcher that fires a macOS notification when
  a tracked % crosses a configurable threshold.
- The `PENDING.md` convention: parked issues surfaced as a `pending: N`
  count in the statusline.
- `SessionStart` hook now self-recalibrates instead of just telling the user
  to run `/usage-recalibrate` — when the session or weekly window has gone
  stale, it drives the browser and recalibrates on its own before doing
  anything else that turn.
