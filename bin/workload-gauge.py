#!/usr/bin/env python3
"""workload-gauge -- tell an I/O-bound session apart from a compute-bound one.

The whole point is the parallelize-vs-serialize call: I/O-bound work (waiting
on network, disk, an API, CI, you typing) is free to stack many-at-once
because the chips sit idle; compute-bound work (a chip -- CPU or GPU -- pegged
near 100% doing math) must run one-at-a-time because a second job just splits
the same 100%. This reads what Activity Monitor reads and prints which side
the machine is on right now, plus the advice that follows from it.

Everything here is stdlib-only and needs NO sudo -- the one usually-privileged
number, live GPU utilization, comes from `ioreg` (the IOAccelerator
PerformanceStatistics dict), not `powermetrics`, precisely so this never
prompts for a password.

Signals, and where each comes from:
  CPU busy%  -- `top -l 2` second sample (an actual ~1s interval, not the
                since-boot average the first sample would give)
  GPU util%  -- `ioreg -r -c IOAccelerator` -> "Device Utilization %"
  disk MB/s  -- `iostat` second sample (again a real 1s interval)
  net  MB/s  -- `netstat -w1 -c2` best-effort (skipped if unparseable)
  RAM        -- `memory_pressure` free%, `sysctl vm.swapusage` for swap
  load/cores -- `sysctl vm.loadavg` / `hw.ncpu`
  battery    -- `pmset -g batt` (level, charging or not, time left); a Mac
                without a battery simply shows none

Two independent gauges, NOT a split that sums to 100 -- because "how pegged
are the chips" and "how much data is flowing" are genuinely separate
questions, and faking a single iowait% macOS doesn't actually expose would be
a confidently-wrong number. The verdict is whichever gauge dominates.

Usage:
  workload-gauge              one reading, human-readable
  workload-gauge --watch      refresh every 1s until Ctrl-C
  workload-gauge --json       one reading as JSON
  workload-gauge --segment    compact one-line status, read from cache (instant,
                              never samples) -- for embedding in a statusline
  workload-gauge --watch-cache  background writer that keeps the cache fresh;
                              auto-spawned by --segment, self-exits when idle
"""
import json
import os
import re
import subprocess
import sys
import time

# ---- ANSI (skipped when not a TTY or when --json) ---------------------------
# CLICOLOR_FORCE=1 forces color even through a pipe (the de-facto standard env,
# same one `ls`/`grep` honor) -- lets a recorder like asciinema capture the
# colored --watch view even though its capture pipe isn't a TTY.
_TTY = sys.stdout.isatty() or os.environ.get("CLICOLOR_FORCE") == "1"
def c(code, s):
    return f"\033[{code}m{s}\033[0m" if _TTY else s
DIM, BOLD = "2", "1"
RED, YEL, GRN, CYA, MAG = "31", "33", "32", "36", "35"

# I/O throughput knee: MB/s at which the I/O gauge reads 50%. A soft saturating
# curve io/(io+KNEE) keeps the number interpretable without pretending disks
# have one true "max" -- 40 MB/s of sustained traffic is already a busy bus.
IO_KNEE_MBPS = 40.0

# ---- statusline cache plumbing ---------------------------------------------
# The lag-vs-staleness resolution: a sample costs ~1s, far too slow to run on
# every statusline render. So the render NEVER samples -- it reads CACHE_PATH
# instantly. Freshness comes from a separate background writer (--watch-cache)
# that re-samples every WRITE_EVERY seconds. The writer only lives while a
# session is actually rendering the statusline: each render bumps KEEPALIVE,
# and the writer exits once KEEPALIVE goes untouched for IDLE_EXIT seconds, so
# nothing runs when no Claude session is open. If the writer dies and the
# cache ages past STALE_AFTER, the segment shows a ⚠ rather than a stale
# number -- exactly the "we don't want it stale" guarantee.
_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(_DIR, ".workload-gauge-cache.json")
KEEPALIVE = os.path.join(_DIR, ".workload-gauge-keepalive")
LOCK_PATH = os.path.join(_DIR, ".workload-gauge-writer.lock")
WRITE_EVERY = 3.0     # writer re-samples this often
STALE_AFTER = 12.0    # cache older than this => show ⚠, don't trust the number
IDLE_EXIT = 90.0      # writer self-exits after this long with no render
POWER_POLL = 1.0      # the writer reads the power source this often (0.27.0)


def _run(cmd, timeout=6):
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout).stdout
    except Exception:
        return ""


def gpu_util():
    """GPU utilization % + in-use GPU memory (bytes), no sudo. Returns (pct, mem)
    or (None, None) if this machine's IOAccelerator doesn't report it."""
    out = _run(["ioreg", "-r", "-c", "IOAccelerator"])
    m = re.search(r'"Device Utilization %"=(\d+)', out)
    mem = re.search(r'"In use system memory"=(\d+)', out)
    return (int(m.group(1)) if m else None,
            int(mem.group(1)) if mem else None)


def cpu_and_disk():
    """Kick off the two ~1s interval samplers (top, iostat) concurrently so the
    whole reading costs ~1s wall, not ~2s. Returns (user, sys, idle, disk_mbps)."""
    top = subprocess.Popen(["top", "-l", "2", "-n", "0", "-s", "1"],
                           stdout=subprocess.PIPE, text=True)
    ios = subprocess.Popen(["iostat", "-d", "-w", "1", "-c", "2"],
                           stdout=subprocess.PIPE, text=True)
    top_out, _ = top.communicate(timeout=8)
    ios_out, _ = ios.communicate(timeout=8)

    user = sysu = idle = 0.0
    # Second "CPU usage" line == the real interval; the first is since boot.
    cpu_lines = [l for l in top_out.splitlines() if "CPU usage" in l]
    if cpu_lines:
        last = cpu_lines[-1]
        for val, key in re.findall(r"([\d.]+)% (\w+)", last):
            if key == "user": user = float(val)
            elif key == "sys": sysu = float(val)
            elif key == "idle": idle = float(val)

    # iostat: header lines then two data rows; each disk contributes 3 numbers
    # (KB/t, tps, MB/s), so MB/s is every 3rd value. Sum the last data row.
    disk_mbps = 0.0
    data_rows = [l for l in ios_out.splitlines()
                 if re.match(r"^\s*[\d.]", l)]
    if data_rows:
        nums = re.findall(r"[\d.]+", data_rows[-1])
        disk_mbps = sum(float(n) for i, n in enumerate(nums) if i % 3 == 2)
    return user, sysu, idle, disk_mbps


def net_mbps():
    """Best-effort aggregate network MB/s. netstat's format varies; if we can't
    trust the parse we return 0.0 rather than a made-up number."""
    out = _run(["netstat", "-w", "1", "-c", "2"], timeout=5)
    rows = [l for l in out.splitlines() if re.match(r"^\s*\d", l)]
    if not rows:
        return 0.0
    nums = re.findall(r"\d+", rows[-1])
    # Aggregate layout: in[pkts errs bytes] out[pkts errs bytes] colls
    if len(nums) >= 6:
        return (int(nums[2]) + int(nums[5])) / 1e6
    return 0.0


def mem_status():
    """(free_pct, swap_used_mb)."""
    free_pct = None
    mp = _run(["memory_pressure"], timeout=5)
    m = re.search(r"free percentage:\s*(\d+)%", mp)
    if m:
        free_pct = int(m.group(1))
    swap_mb = None
    sw = _run(["sysctl", "-n", "vm.swapusage"])
    m = re.search(r"used\s*=\s*([\d.]+)M", sw)
    if m:
        swap_mb = float(m.group(1))
    return free_pct, swap_mb


def loadavg():
    out = _run(["sysctl", "-n", "vm.loadavg"])
    nums = re.findall(r"[\d.]+", out)
    return [float(n) for n in nums[:3]] if len(nums) >= 3 else [0, 0, 0]


def top_procs(n=4):
    """The point of naming them: 'compute-bound' is only actionable if you know
    WHICH job to serialize. `ps -r` sorts by CPU; %cpu can exceed 100 because
    it sums across cores (a multithreaded job spanning 4 cores reads ~400%),
    which is itself the tell that a job is genuinely chewing compute."""
    out = _run(["ps", "-Aceo", "pcpu,rss,comm", "-r"])
    procs = []
    for line in out.splitlines()[1:]:
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pcpu = float(parts[0])
            rss_mb = int(parts[1]) / 1024
        except ValueError:
            continue
        if pcpu < 1.0:
            break  # already sorted desc; nothing below is worth showing
        procs.append((pcpu, rss_mb, parts[2].strip()))
        if len(procs) >= n:
            break
    return procs


def ncpu():
    out = _run(["sysctl", "-n", "hw.ncpu"])
    try:
        return int(out.strip())
    except ValueError:
        return 0


# ---- battery (0.24.0) -------------------------------------------------------
# Read by the background writer with the rest of the sample, so a redraw never
# shells out for it. `pmset -g batt` needs no sudo and answers in a few
# milliseconds. Set CLAUDE_USAGE_BATTERY=0 to leave the battery out.
BATTERY_CELLS = 4
BATTERY_LOW = 20        # under this the cell turns red and pulses
BATTERY_CRITICAL = 10   # under this it carries a warning mark as well
_BATTERY_EIGHTHS = "▏▎▍▌▋▊▉"
_BATTERY_STATES = {
    "discharging": "discharging",
    "charging": "charging",
    "finishing charge": "charging",
    "charged": "full",
    "ac attached": "held",
}


def battery_enabled():
    return os.environ.get("CLAUDE_USAGE_BATTERY", "1").strip() != "0"


def battery_status(text=None):
    """{"pct", "state", "minutes", "on_ac"} from `pmset -g batt`, or None on a
    Mac without a battery (or when the report can't be read). `state` is one
    of discharging / charging / full / held (plugged in, not charging);
    `minutes` is pmset's own estimate, None while it has none."""
    if text is None:
        text = _run(["pmset", "-g", "batt"], timeout=3)
    line = next((l for l in text.splitlines() if "InternalBattery" in l), None)
    if line is None:
        return None
    level = re.search(r"(\d{1,3})%", line)
    if level is None:
        return None
    on_ac = "'AC Power'" in text
    parts = [p.strip() for p in line.split(";")]
    raw = parts[1].lower() if len(parts) > 1 else ""
    state = _BATTERY_STATES.get(raw, "held" if on_ac else "discharging")
    left = re.search(r"(\d+):(\d{2}) remaining", line)
    minutes = int(left.group(1)) * 60 + int(left.group(2)) if left else None
    if state == "full" or (minutes == 0 and state != "discharging"):
        minutes = None
    return {"pct": max(0, min(100, int(level.group(1)))), "state": state,
            "minutes": minutes, "on_ac": on_ac}


def battery_interval(battery):
    """How often the writer samples. On battery it eases, so the gauge itself
    draws less from a battery that is running down; it never stops."""
    if not battery or battery.get("state") != "discharging":
        return WRITE_EVERY
    return 8.0 if battery.get("pct", 100) < BATTERY_LOW else 5.0


def battery_color(battery):
    if battery["state"] in ("charging", "full", "held") and battery["pct"] >= BATTERY_LOW:
        return GRN
    pct = battery["pct"]
    return RED if pct < BATTERY_LOW else YEL if pct < 50 else GRN


def battery_cells(pct, cells=BATTERY_CELLS, rising=0, ascii_only=False):
    """The inside of the battery glyph, `cells` wide. `rising` (0-7) lifts the
    cell at the fill's edge by that many eighths: the charging motion."""
    eighths = int(round(pct / 100 * cells * 8))
    if pct > 0:
        eighths = max(1, eighths)
    if rising and eighths < cells * 8:
        whole = eighths // 8
        eighths = whole * 8 + (eighths % 8 + rising) % 8
    full, part = divmod(min(eighths, cells * 8), 8)
    if ascii_only:
        filled = full + (1 if part >= 4 else 0)
        return "#" * filled + "-" * (cells - filled)
    body = "█" * full + (_BATTERY_EIGHTHS[part - 1] if part else "")
    return body + "░" * (cells - len(body))


def fmt_minutes(minutes):
    return f"{minutes // 60}:{minutes % 60:02d}"


def fmt_battery(battery, now_ts=None, color=True, ascii_only=False, live=True):
    """The battery as one small cell of the status line, e.g. `█▎░░ 35% 2:10`:
    the same filled and empty blocks as the work progress bar. (0.24.0 drew
    thin walls around it; in Apple's Terminal the left wall vanished into the
    fill and the right one stood alone like a stray bar.)

    Alive without being loud: while charging the fill's edge rises a step per
    redraw; under BATTERY_LOW on battery the cell breathes between two reds.
    Full or held on the charger it sits still. `live=False` draws every state
    still, and NO_COLOR (or color=False) leaves the colour out."""
    if not battery:
        return ""
    now_ts = time.time() if now_ts is None else now_ts
    beat = int(now_ts // 2)
    pct, state = battery["pct"], battery["state"]
    charging = state == "charging"
    low = state == "discharging" and pct < BATTERY_LOW
    rising = beat % 8 if (charging and live) else 0
    inside = battery_cells(pct, rising=rising, ascii_only=ascii_only)
    glyph = f"[{inside}]" if ascii_only else f"{inside} "
    text = f"{pct}%"
    if charging:
        text = ("+" if ascii_only else "⚡") + text
    if battery.get("minutes") and state in ("discharging", "charging"):
        text += " " + fmt_minutes(battery["minutes"])
    if state == "discharging" and pct < BATTERY_CRITICAL:
        text += " !" if ascii_only else " ⚠"
    cell = f"{glyph}{text}"
    if not color or os.environ.get("NO_COLOR", "") != "":
        return cell
    code = battery_color(battery)
    if low and (not live or beat % 2 == 0):
        code = "1;" + code
    elif state in ("full", "held"):
        code = DIM + ";" + code
    return f"\033[{code}m{cell}\033[0m"


def sample():
    user, sysu, idle, disk = cpu_and_disk()
    gpu, gpu_mem = gpu_util()
    net = net_mbps()
    free_pct, swap_mb = mem_status()
    la = loadavg()
    cores = ncpu()
    procs = top_procs()

    cpu_busy = round(user + sysu, 1)
    # Compute gauge = the dominant chip peg. Whichever chip is closest to 100%
    # is the one a second job would have to fight for.
    chip = max(cpu_busy, gpu or 0)
    chip_name = "GPU" if (gpu or 0) >= cpu_busy else "CPU"
    # I/O gauge = throughput saturation, soft-kneed so it's readable.
    io_flow = disk + net
    io_pct = round(100 * io_flow / (io_flow + IO_KNEE_MBPS), 0)

    # Verdict. A chip clearly pegged and clearly above I/O => serialize. Real
    # data flowing and out-pacing the chips => parallelize. Otherwise the
    # machine just isn't saturated on either axis.
    if chip >= 65 and chip >= io_pct + 15:
        verdict, klass = f"COMPUTE-BOUND ({chip_name})", "compute"
    elif io_pct >= 40 and io_pct > chip:
        verdict, klass = "I/O-BOUND", "io"
    elif chip < 15 and io_pct < 15:
        verdict, klass = "IDLE", "idle"
    else:
        verdict, klass = "MIXED / not saturated", "mixed"

    return {
        "class": klass, "verdict": verdict,
        "compute_pct": round(chip, 0), "chip": chip_name,
        "io_pct": io_pct,
        "cpu_user": round(user, 0), "cpu_sys": round(sysu, 0),
        "cpu_idle": round(idle, 0), "cpu_busy": cpu_busy,
        "gpu_pct": gpu, "gpu_mem_gb": round(gpu_mem / 1e9, 1) if gpu_mem else None,
        "disk_mbps": round(disk, 1), "net_mbps": round(net, 1),
        "ram_free_pct": free_pct, "swap_mb": swap_mb,
        "load": la, "cores": cores,
        "battery": battery_status() if battery_enabled() else None,
        "top": [{"cpu": round(p, 0), "rss_mb": round(r, 0), "name": nm}
                for p, r, nm in procs],
    }


def bar(pct, width=24):
    fill = int(round((pct or 0) / 100 * width))
    return "█" * fill + "░" * (width - fill)


def advice(s):
    if s["class"] == "compute":
        return f"Serialize: run one {s['chip']}-heavy job at a time -- a second just splits the same 100%."
    if s["class"] == "io":
        return "Parallelize freely: the chips are idle, so overlapping I/O work is basically free."
    if s["class"] == "idle":
        return "Nothing's saturated -- start whatever you like."
    return "Neither axis is pegged -- room to add work, but watch which gauge climbs first."


def color_for(pct):
    return RED if pct >= 80 else YEL if pct >= 50 else GRN


def render(s):
    la = s["load"]
    cores = s["cores"] or 1
    over = la[0] > cores
    load_str = f"load {la[0]:.1f} / {cores} cores"
    if over:
        load_str = c(YEL, load_str + "  ⚠ oversubscribed")
    else:
        load_str = c(DIM, load_str)

    lines = []
    lines.append(f"  {c(BOLD, 'WORKLOAD GAUGE')}   {load_str}")
    lines.append("")
    lines.append(f"  Compute  {c(color_for(s['compute_pct']), bar(s['compute_pct']))}  "
                 f"{c(BOLD, str(int(s['compute_pct'])) + '%'):>3}   {c(DIM, s['chip'] + '-side')}")
    lines.append(f"  I/O      {c(color_for(s['io_pct']), bar(s['io_pct']))}  "
                 f"{c(BOLD, str(int(s['io_pct'])) + '%')}")
    lines.append("")
    vcolor = {"compute": MAG, "io": CYA, "idle": DIM, "mixed": YEL}[s["class"]]
    lines.append(f"  → {c(vcolor, c(BOLD, s['verdict']))}.  {advice(s)}")
    lines.append("")

    gpu_str = f"{s['gpu_pct']}%" if s["gpu_pct"] is not None else "n/a"
    if s["gpu_mem_gb"]:
        gpu_str += f"  ({s['gpu_mem_gb']} GB)"
    lines.append(c(DIM, f"  CPU  {int(s['cpu_user'])}% user · {int(s['cpu_sys'])}% sys "
                       f"· {int(s['cpu_idle'])}% idle        GPU  {gpu_str}"))

    ram_bits = []
    if s["ram_free_pct"] is not None:
        ram_bits.append(f"{s['ram_free_pct']}% free")
    if s["swap_mb"]:
        ram_bits.append(f"swap {s['swap_mb']/1024:.1f} GB used")
    ram_line = "  RAM  " + " · ".join(ram_bits)
    heavy_swap = (s["swap_mb"] or 0) > 1024 or (s["ram_free_pct"] or 100) < 20
    if heavy_swap:
        ram_line = c(RED, ram_line + "   ⚠ in swap -- RAM is the real bottleneck; don't stack big models")
    else:
        ram_line = c(DIM, ram_line)
    lines.append(ram_line)

    if s.get("battery"):
        b = s["battery"]
        words = {"discharging": "on battery", "charging": "charging",
                 "full": "charged", "held": "plugged in, not charging"}[b["state"]]
        if b.get("minutes") and b["state"] in ("discharging", "charging"):
            words += f" · {fmt_minutes(b['minutes'])} " + ("left" if b["state"] == "discharging" else "to full")
        lines.append("  " + c(battery_color(b), f"PWR  {fmt_battery(b, color=False, live=False)}") + c(DIM, f"  {words}"))

    if s["top"]:
        lines.append("")
        lines.append(c(DIM, "  who's eating it:"))
        for p in s["top"]:
            over = "" if p["cpu"] <= 100 else c(YEL, f"  ({int(p['cpu']//100)+1} cores)")
            lines.append(c(color_for(min(p["cpu"], 100)),
                          f"    {int(p['cpu']):>4}% cpu")
                         + c(DIM, f"  {int(p['rss_mb']):>5} MB  {p['name']}") + over)
    return "\n".join(lines)


# ---- cache read/write + writer lifecycle -----------------------------------
def write_cache(s, ts=None):
    """`ts` is when the expensive sample was taken: a rewrite that only
    carries a new power state keeps the sample's own time, so the stale
    mark still means what it says."""
    s = dict(s, ts=time.time() if ts is None else ts)
    tmp = CACHE_PATH + ".tmp"  # one writer process, its two threads take turns
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, CACHE_PATH)  # atomic; a reader never sees a half-written file


def read_cache():
    """Returns (data, age_seconds) or (None, None) if there's no cache yet."""
    try:
        with open(CACHE_PATH) as f:
            d = json.load(f)
        return d, time.time() - d.get("ts", 0)
    except Exception:
        return None, None


def touch_keepalive():
    """Marks a render by the keepalive's modification time. Its contents are
    left alone on purpose: a writer from before 0.27.0 reads the time written
    inside the file, so once every render runs this version it sees no new
    render, leaves within IDLE_EXIT, and the next render starts this
    version's writer in its place."""
    try:
        with open(KEEPALIVE, "a"):
            pass
        os.utime(KEEPALIVE, None)
    except Exception:
        pass


def keepalive_age():
    """Seconds since a render last touched the keepalive, from the file's
    modification time. (Before 0.27.0 the time was written into the file and
    read back; a read landing between a render's truncate and its write found
    the file empty, and the writer took that as no render for ages and quit.)"""
    try:
        return max(0.0, time.time() - os.stat(KEEPALIVE).st_mtime)
    except OSError:
        return 1e9


def battery_key(battery):
    """What a power-state change is: the source, the state, the level. The
    time-left estimate moves on its own and rides along with the next write."""
    if not battery:
        return None
    return (battery.get("state"), battery.get("on_ac"), battery.get("pct"))


def _script_mtime():
    try:
        return os.stat(os.path.abspath(__file__)).st_mtime
    except OSError:
        return None


def ensure_writer():
    """Spawn a detached background writer if one isn't already holding the lock.
    Cheap to call every render: the flock try-acquire below is the real guard."""
    import fcntl
    try:
        f = open(LOCK_PATH, "w")
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.close()  # nobody holds it -> no writer alive -> start one
    except (IOError, OSError):
        return  # a writer already holds the lock; nothing to do
    try:
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--watch-cache"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def watch_cache_loop(poll=None, max_seconds=None):
    """The background writer. Holds the lock for its whole life so only one runs,
    refreshes the cache every WRITE_EVERY, and exits once no render has touched
    the keepalive for IDLE_EXIT seconds.

    The power source is watched apart from the rest (0.27.0). A thread reads
    `pmset -g batt` every POWER_POLL seconds (it answers in milliseconds) and,
    the moment the state, the source or the level differs from what the cache
    holds, rewrites the cache with the new battery and the last sample's other
    numbers, so plugging in or unplugging shows on the next redraw instead of
    after the next full sample (up to 15 seconds before). The expensive
    samplers keep their own cadence, and a redraw still only reads the cache.

    The writer also leaves when its own file changes (an update was
    installed), so the next redraw starts one running the new code instead of
    the old one carrying on for as long as a session stays open."""
    import fcntl
    import threading
    poll = POWER_POLL if poll is None else poll
    f = open(LOCK_PATH, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (IOError, OSError):
        return  # lost the race to another writer
    touch_keepalive()  # the spawner is about to render; count that as activity
    born, own_mtime = time.time(), _script_mtime()
    guard, stop = threading.Lock(), threading.Event()
    held = {"reading": None, "battery": None, "polled": False}

    def read_power():
        try:
            return battery_status() if battery_enabled() else None
        except Exception:
            return held["battery"]

    def watch_power():
        while not stop.wait(poll):
            battery = read_power()
            with guard:
                changed = battery_key(battery) != battery_key(held["battery"])
                held["battery"], held["polled"] = battery, True
                if changed and held["reading"] is not None:
                    # the sample's age is judged against the longer of the
                    # two cadences until the next sample lands
                    every = max(float(held["reading"].get("every") or WRITE_EVERY),
                                battery_interval(battery))
                    try:
                        write_cache(dict(held["reading"], battery=battery, every=every),
                                    ts=held["reading"].get("ts"))
                    except Exception:
                        pass

    watcher = threading.Thread(target=watch_power, name="power", daemon=True)
    watcher.start()
    try:
        while keepalive_age() < IDLE_EXIT:
            if max_seconds is not None and time.time() - born > max_seconds:
                break
            reading = sample()  # costs a few seconds: top, iostat and netstat each wait
            with guard:
                if held["polled"]:  # the watcher's reading is the newer one
                    reading["battery"] = held["battery"]
                else:
                    held["battery"] = reading.get("battery")
                every = battery_interval(reading.get("battery"))
                reading = dict(reading, every=every, ts=time.time())
                held["reading"] = reading
                write_cache(reading, ts=reading["ts"])
            # Sleep in short slices: the cadence follows a power change at
            # once, and an idle or replaced writer leaves within a second.
            slept = 0.0
            while slept < every:
                time.sleep(min(poll, every - slept))
                slept += poll
                with guard:
                    every = battery_interval(held["battery"])
                if keepalive_age() >= IDLE_EXIT or _script_mtime() != own_mtime:
                    break
            if _script_mtime() != own_mtime:
                break
    finally:
        stop.set()
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def segment():
    """One compact, colored statusline line, read purely from cache -- never
    samples, so it can't lag a render. Bumps the keepalive and makes sure the
    background writer is alive. ANSI is forced on (statuslines render it even
    though stdout isn't a TTY here)."""
    touch_keepalive()
    ensure_writer()
    d, age = read_cache()

    def sc(code, s):
        return f"\033[{code}m{s}\033[0m"

    if d is None:
        return sc(DIM, "⚙ workload …")  # first render before the writer's first sample
    stale_after = STALE_AFTER + max(0.0, float(d.get("every") or WRITE_EVERY) - WRITE_EVERY) * 2
    if age is not None and age > stale_after:
        return sc(YEL, f"⚙ workload ⚠ stale ({int(age)}s)")

    glyph = {"compute": "⚙", "io": "⇄", "idle": "·", "mixed": "◐"}[d["class"]]
    verb = {"compute": f"serialize·{d['chip']}", "io": "parallelize",
            "idle": "idle", "mixed": "mixed"}[d["class"]]
    vcolor = {"compute": MAG, "io": CYA, "idle": DIM, "mixed": YEL}[d["class"]]
    comp = sc(color_for(d["compute_pct"]), f"{int(d['compute_pct'])}%")
    io = sc(color_for(d["io_pct"]), f"{int(d['io_pct'])}%")
    # RAM shown always as memory pressure/used % (100 - free), so it reads the
    # same direction as the other two gauges: high = hot = red. The ⚠swap
    # marker below still fires separately once RAM is actually the bottleneck.
    ram_seg = ""
    if d.get("ram_free_pct") is not None:
        used = max(0, 100 - d["ram_free_pct"])
        ram_seg = f" ram {sc(color_for(used), str(int(used)) + '%')}"
    out = f"{glyph} compute {comp} io {io}{ram_seg} {sc(vcolor, '→ ' + verb)}"
    if (d.get("swap_mb") or 0) > 1024 or (d.get("ram_free_pct") or 100) < 20:
        out += "  " + sc(RED, "⚠swap")
    if d.get("battery") and battery_enabled():
        live = os.environ.get("CLAUDE_USAGE_PROGRESS_LIVE", "1").strip() != "0"
        ascii_only = os.environ.get("CLAUDE_USAGE_PROGRESS_ASCII", "").strip() not in ("", "0")
        out += "  " + fmt_battery(d["battery"], ascii_only=ascii_only, live=live)
    return out


def main():
    args = sys.argv[1:]
    if "--watch-cache" in args:
        watch_cache_loop()
        return
    if "--segment" in args:
        print(segment())
        return
    if "--json" in args:
        print(json.dumps(sample(), indent=2))
        return
    if "--watch" in args:
        # An optional integer after --watch caps the number of refreshes then
        # exits (e.g. `--watch 8`) -- handy for a scripted recording; without it
        # it loops until Ctrl-C.
        idx = args.index("--watch")
        cap = int(args[idx + 1]) if idx + 1 < len(args) and args[idx + 1].isdigit() else None
        frames = 0
        try:
            while cap is None or frames < cap:
                s = sample()
                sys.stdout.write("\033[2J\033[H" if _TTY else "")
                print(render(s))
                sys.stdout.flush()
                frames += 1
                if cap is None or frames < cap:
                    time.sleep(1)  # sample() itself already costs ~1s
        except KeyboardInterrupt:
            print()
        return
    print(render(sample()))


if __name__ == "__main__":
    main()
