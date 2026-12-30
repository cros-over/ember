#!/usr/bin/env python3
import argparse
import curses
import fcntl
import os
import re
import signal
import subprocess
import sys
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("EMBER_BUILD_ROOT") or Path.home() / "ember-build")
SIDE = 28
STEP = re.compile(rb"\[(\d+)/(\d+)\] ([\dhms.]+) (\S) (.*)")
CLOCK = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?([\d.]+)s")
RESULT = re.compile(rb"\s*([\dhms.]+) Build (Succeeded|Failure)")
ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]")
PROBLEM = re.compile(r"FAILED|\berror:|Build Failure")


def seconds(text):
    match = CLOCK.fullmatch(text)
    if not match:
        return 0.0
    return int(match[1] or 0) * 3600 + int(match[2] or 0) * 60 + float(match[3])


def duration(value):
    value = max(0, int(value))
    hours, minutes = value // 3600, value // 60 % 60
    if hours:
        return f"{hours}h {minutes}m {value % 60}s"
    return f"{minutes}m {value % 60}s" if minutes else f"{value}s"


def clock(moment):
    return f"{moment.month}/{moment.day} {moment.hour % 12 or 12}:{moment:%M}{'pm' if moment.hour > 11 else 'am'}"


class Reference:
    """Wall-clock cost of each step in an earlier build's log."""

    def __init__(self, path):
        self.costs = {}
        finished = []
        with open(path, "rb") as log:
            for line in log:
                if b"Entering directory" in line:
                    self._add(finished)
                    finished = []
                elif line.startswith(b"["):
                    match = STEP.match(line)
                    if match and match[4] == b"F":
                        finished.append((seconds(match[3].decode()), match[5].strip()))
        self._add(finished)

    def _add(self, finished, spread=25):
        last = len(finished) - 1
        for index, (_, name) in enumerate(finished):
            low, high = max(0, index - spread), min(last, index + spread)
            if high > low:
                self.costs[name] = (finished[high][0] - finished[low][0]) / (high - low)


class Progress:
    """Steps, timing and recent lines parsed from a Siso log."""

    def __init__(self):
        self.lines = deque(maxlen=3000)
        self.added = 0
        self.reset()

    def reset(self):
        self.done = self.total = 0
        self.time = 0.0
        self.result = None
        self.interrupted = False
        self.finished = set()
        self.history = []
        self.reference = None
        self.known = 0
        self.known_cost = 0.0

    def feed(self, line):
        self.lines.append(line)
        self.added += 1
        if line.startswith(b"["):
            match = STEP.match(line)
            if match:
                self._step(match)
        elif b"Entering directory" in line:
            self.reset()
        elif b"interrupt by signal" in line:
            self.interrupted = True
        else:
            match = RESULT.match(line)
            if match:
                self.time = seconds(match[1].decode())
                self.result = match[2].decode()

    def _step(self, match):
        done, total = int(match[1]), int(match[2])
        if done < self.done:
            self.history.clear()
        self.done, self.total = done, total
        self.time = seconds(match[3].decode())
        if match[4] == b"F":
            name = match[5].strip()
            if name not in self.finished:
                self.finished.add(name)
                self._count(name)
        if not self.history or self.time - self.history[-1][0] >= 10:
            self.history.append((self.time, total - done, self.known_cost))

    def _count(self, name):
        cost = self.reference.costs.get(name) if self.reference else None
        if cost is not None:
            self.known += 1
            self.known_cost += cost

    def choose(self, references):
        """Use the earlier build that shares the most steps, if it covers most of this one."""
        overlap = lambda item: sum(name in item.costs for name in self.finished)
        best = max(references, key=overlap, default=None)
        if not best or overlap(best) < 0.8 * len(self.finished):
            return
        self.reference = best
        self.reference_cost = sum(best.costs.values())

    def replay(self, lines):
        """Rebuild the cost history after a reference has been chosen."""
        self.finished.clear()
        self.history.clear()
        self.known, self.known_cost, self.done = 0, 0.0, 0
        for line in lines:
            match = STEP.match(line)
            if match:
                self._step(match)

    def remaining(self):
        """Approximate seconds left, or None when there is too little to go on."""
        left = self.total - self.done
        if self.time < 120 or left <= 5 or len(self.history) < 3:
            return None
        index, amount = 1, left
        if self.reference and self.known >= 0.8 * len(self.finished):
            unseen = len(self.reference.costs) - self.known
            if 0.3 * left <= unseen <= 1.1 * left:
                index, amount = 2, self.reference_cost - self.known_cost
        now = (self.time, left, self.known_cost)
        settled = [entry for entry in self.history if entry[0] >= min(120, self.time / 2)]
        window = 1800 if index == 2 else 3600
        recent = next((e for e in settled if e[0] >= self.time - window), now)
        estimates = []
        for start in (settled[0] if settled else now, recent):
            progress = abs(now[index] - start[index])
            if progress > 0:
                estimates.append(amount * (now[0] - start[0]) / progress)
        return sum(estimates) / len(estimates) if estimates else None


def stat(pid):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    name, fields = text[text.index("(") + 1:text.rindex(")")], text[text.rindex(")") + 2:].split()
    if fields[0] in "ZX":
        return None
    return {"name": name, "parent": int(fields[1]), "session": int(fields[3]),
            "ticks": sum(map(int, fields[11:15])), "started": int(fields[19])}


def processes():
    found = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            info = stat(entry)
            if info:
                found[int(entry)] = info
    return found


def compilers(table):
    """PIDs of running Siso builds, newest first."""
    found = []
    for pid, info in table.items():
        if info["name"] == "siso":
            try:
                arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if b"ninja" in arguments[1:3]:
                found.append(pid)
    return sorted(found, key=lambda pid: table[pid]["started"], reverse=True)


class Usage:
    """CPU and memory of a process and all its descendants."""

    def __init__(self):
        self.cpu = None
        self.memory = 0
        self.before = None

    def update(self, root, table):
        children = {}
        for pid, info in table.items():
            children.setdefault(info["parent"], []).append(pid)
        tree, queue = [], [root] if root in table else []
        while queue:
            pid = queue.pop()
            tree.append(pid)
            queue += children.get(pid, [])
        now, ticks, pages = time.monotonic(), 0, 0
        for pid in tree:
            ticks += table[pid]["ticks"]
            try:
                _, resident, shared = Path(f"/proc/{pid}/statm").read_text().split()[:3]
                pages += int(resident) - int(shared)
            except (OSError, ValueError):
                pass
        if self.before:
            used = max(0, ticks - self.before[1]) / os.sysconf("SC_CLK_TCK")
            percent = min(100, 100 * used / (now - self.before[0]) / os.cpu_count())
            self.cpu = percent if self.cpu is None else (self.cpu + percent) / 2
        self.before = now, ticks
        self.memory = pages * os.sysconf("SC_PAGE_SIZE")


class Build:
    """A build to watch. `child` is set only for one this monitor started."""

    def __init__(self, log, pid=None, child=None):
        self.log, self.pid, self.child = Path(log), pid, child
        self.progress = Progress()
        self.usage = Usage()
        self.offset, self.partial = 0, b""
        self.running = pid is not None
        self.stopping = None
        self.checked = 0
        info = stat(pid) if pid else None
        self.identity = info and info["started"]
        self.begun = time.time()
        if info:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
            self.begun -= uptime - info["started"] / os.sysconf("SC_CLK_TCK")
        self.elapsed = 0.0
        self.finish = None
        self.estimated = 0.0
        self.read()

    def read(self):
        try:
            size = self.log.stat().st_size
            if size < self.offset:
                self.offset, self.partial = 0, b""
                self.progress.reset()
            if size == self.offset:
                return
            with open(self.log, "rb") as log:
                log.seek(self.offset)
                while chunk := log.read(1 << 20):
                    self.offset += len(chunk)
                    *lines, self.partial = (self.partial + chunk).split(b"\n")
                    for line in lines:
                        self.progress.feed(line)
        except FileNotFoundError:
            pass

    def compare(self):
        """Look for an earlier build to base the estimate on, once at 500 steps and again at 5000."""
        steps = len(self.progress.finished)
        if self.progress.reference or not self.running or steps < 500 or self.checked >= steps // 5000 + 1:
            return
        self.checked = steps // 5000 + 1 if steps < 10000 else 1 << 30
        logs = [path for path in ROOT.glob("*.log")
                if path.stat().st_size > 1_000_000 and not path.samefile(self.log)]
        self.progress.choose([Reference(path) for path in logs])
        if self.progress.reference:
            with open(self.log, "rb") as log:
                text = log.read(self.offset)
            start = text.rfind(b"Entering directory")
            self.progress.replay(text[max(start, 0):].split(b"\n")[:-1])
            self.estimated = 0.0

    def tick(self, table):
        if self.running:
            if self.child:
                self.running = self.child.poll() is None
                self.elapsed = time.time() - self.begun
            else:
                self.running = self.pid in table and table[self.pid]["started"] == self.identity
            if self.running:
                self.usage.update(self.pid, table)
                self.elapsed = time.time() - self.begun
        self.read()
        self.compare()
        if not self.running:
            if not self.child:
                self.elapsed = self.progress.time
            self.finish = None
        elif time.monotonic() - self.estimated >= 10:
            self.estimated = time.monotonic()
            left = self.progress.remaining()
            quiet = max(0, time.time() - self.log.stat().st_mtime) if self.log.exists() else 0
            self.finish = None if left is None else time.time() + left - quiet
        if self.stopping and self.running and time.monotonic() - self.stopping > 15:
            self.stopping = time.monotonic()
            self._signal(self._session(table), signal.SIGTERM)

    def _session(self, table):
        return [pid for pid, info in table.items() if info["session"] == self.child.pid]

    @staticmethod
    def _signal(pids, number):
        for pid in pids:
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass

    def stop(self):
        if not self.child or self.stopping or self.child.poll() is not None:
            return
        self.stopping = time.monotonic()
        table = processes()
        session = self._session(table)
        siso = [pid for pid in compilers(table) if pid in session]
        self._signal(siso or session, signal.SIGINT if siso else signal.SIGTERM)

    def state(self):
        if self.running:
            return "STOPPING" if self.stopping else "BUILDING"
        if self.stopping or self.progress.interrupted:
            return "STOPPED"
        if self.child:
            return "DONE" if self.child.returncode == 0 else "FAILED"
        return {"Succeeded": "DONE", "Failure": "FAILED"}.get(self.progress.result, "ENDED")


def log_of(pid):
    try:
        target = os.readlink(f"/proc/{pid}/fd/1")
    except OSError:
        return None
    return target if os.path.isfile(target) else None


def inside_root(pid):
    try:
        return Path(os.readlink(f"/proc/{pid}/cwd")).is_relative_to(ROOT.resolve())
    except OSError:
        return False


def attach(table):
    for pid in compilers(table):
        log = log_of(pid)
        if log:
            return Build(log, pid)
    return None


def latest():
    logs = [path for path in ROOT.glob("*.log")
            if path.name.endswith("build.log") or path.name == "pipeline.log"]
    return Build(max(logs, key=lambda path: path.stat().st_mtime)) if logs else None


def start(command, jobs=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    with open(ROOT / "pipeline.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Another build is running. Run the monitor without 'start' to watch it.")
        if any(inside_root(pid) for pid in compilers(processes())):
            sys.exit("A compile is already running. Run the monitor without 'start' to watch it.")
        log = ROOT / "monitor-build.log"
        if log.exists():
            log.replace(ROOT / "monitor-previous.log")
        environment = dict(os.environ)
        if jobs:
            environment["EMBER_JOBS"] = str(jobs)
        with open(log, "wb") as output:
            child = subprocess.Popen(
                ["nice", "-n", "10", *command], stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, start_new_session=True, pass_fds=[lock.fileno()],
                env=environment)
    return Build(log, child.pid, child)


def memory_total():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    return 0


def panel(build):
    gigabytes = lambda value: f"{value / 1024 ** 3:.1f}GB"
    progress, usage = build.progress, build.usage
    cpu = f"{usage.cpu:.0f}%" if build.running and usage.cpu is not None else "-"
    memory = gigabytes(usage.memory) if build.running else "-"
    counted = progress.total > 0
    if build.finish:
        left = max(0, build.finish - time.time())
        estimate = [f"~{duration(left)}", f"~{duration(build.elapsed + left)}",
                    f"~{clock(datetime.now() + timedelta(seconds=left))}"]
    elif build.running:
        last = counted and progress.time >= 120 and progress.total - progress.done <= 5
        estimate = ["last steps" if last else "working it out", "-", "-"]
    else:
        estimate = ["-", "-", "-"]
    return [
        ("MONITOR", None),
        ("CPU: " + cpu, "row"), (f"Mem: {memory} / {gigabytes(memory_total())}", "row"),
        ("STEPS", None),
        (f"Current: {progress.done if counted else '-'}", "row"),
        (f"Left: {progress.total - progress.done if counted else '-'}", "row"),
        (f"Total: {progress.total if counted else '-'}", "row"),
        ("TIME", None),
        ("Elapsed: " + duration(build.elapsed), "row"), ("Estimated:", "row"),
        ("  Left: " + estimate[0], "row"), ("  Total: " + estimate[1], "row"),
        ("  Time: " + estimate[2], "row"),
    ]


def footer(build, asking):
    if asking:
        return "Still building. k: close, keep building   s: stop the build   Esc: go back"
    if not build.running:
        return f"{build.state()}   q: close"
    if build.child:
        return f"{build.state()}   q: close or stop"
    return f"{build.state()}   q: close (the build keeps going)"


def clean(line):
    return ESCAPES.sub("", line.decode(errors="replace").replace("\t", "    ")).rstrip()


def render(build, width, height, scroll=0, asking=False):
    """Rows of (text, log text column, is problem) that fill a width by height screen."""
    wide = width >= SIDE + 24
    side = SIDE if wide else width
    entries = panel(build)
    body = max(height - 2, 0)
    lines = build.progress.lines
    end = max(len(lines) - scroll, 0)
    shown = [clean(lines[index]) for index in range(max(0, end - body), end)] if wide else []
    space = width - side - 4
    rows = []
    for index in range(height - 1):
        title, kind = entries[index] if index < len(entries) else ("", "row")
        left = f"{f' {title} ':=^{side}}" if kind is None else f"# {title[:side - 4]:<{side - 4}} #"
        if not wide:
            rows.append((left, None, False))
        elif index == 0:
            name = f" LOG: {build.log.name}{' (scrolled, End: latest)' if scroll else ''} "
            rows.append((left + f"{name[:width - side]:=^{width - side}}", None, False))
        else:
            text = shown[index - 1] if index <= len(shown) else ""
            rows.append((left + f" {text[:space]:<{space}}  #"[:width - side], side + 1, bool(PROBLEM.search(text))))
    rows.append((f"{f' {footer(build, asking)} '[:width]:=^{width}}", None, False))
    return rows[:height]


def draw(screen, build, scroll, asking):
    height, width = screen.getmaxyx()
    screen.erase()
    for y, (text, column, problem) in enumerate(render(build, width - 1, height, scroll, asking)):
        try:
            screen.addstr(y, 0, text)
            if problem:
                screen.chgat(y, column, max(1, width - column - 3), curses.A_BOLD | curses.color_pair(1))
        except curses.error:
            pass
    screen.refresh()


def watch(screen, build):
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_RED, -1)
    curses.set_escdelay(50)
    screen.timeout(1000)
    scroll, asking, ticked, added = 0, False, 0.0, build.progress.added
    draw(screen, build, scroll, asking)
    while True:
        try:
            key = screen.getch()
        except KeyboardInterrupt:
            key = ord("q")
        page = max(1, screen.getmaxyx()[0] - 3)
        if asking and key in (ord("k"), ord("K")):
            return build
        if asking and key in (ord("s"), ord("S")):
            build.stop()
            asking = False
        elif asking and key == 27:
            asking = False
        elif key in (ord("q"), ord("Q")):
            if not (build.running and build.child):
                return build
            asking = True
        elif key in (curses.KEY_UP, curses.KEY_PPAGE):
            scroll += 1 if key == curses.KEY_UP else page
        elif key in (curses.KEY_DOWN, curses.KEY_NPAGE):
            scroll -= 1 if key == curses.KEY_DOWN else page
        elif key == curses.KEY_END:
            scroll = 0
        if time.monotonic() - ticked >= 1.9:
            ticked = time.monotonic()
            table = processes()
            build.tick(table)
            if not build.running:
                asking = False
                if not build.child and (newer := attach(table)):
                    build, scroll, added = newer, 0, newer.progress.added
        else:
            build.read()
        if scroll:
            scroll += build.progress.added - added
        added = build.progress.added
        scroll = min(max(scroll, 0), max(0, len(build.progress.lines) - page))
        draw(screen, build, scroll, asking)


def main():
    parser = argparse.ArgumentParser(description="Watch an Ember build, or start one and watch it.")
    parser.add_argument("--once", action="store_true", help="print one snapshot and exit")
    actions = parser.add_subparsers(dest="action")
    starter = actions.add_parser("start", help="start build/build.sh and watch it")
    starter.add_argument("--release", action="store_true", help="make a release build")
    starter.add_argument("--jobs", type=int, help="compile jobs to run at once")
    starter.add_argument("command", nargs="*", help="after --, a command to run in place of build.sh")
    options = parser.parse_args()
    os.nice(5)

    if options.action == "start":
        command = options.command or ["bash", str(HERE / "build.sh")] + ["--release"] * options.release
        build = start(command, options.jobs)
    else:
        table = processes()
        build = attach(table)
        if not build and compilers(table):
            sys.exit("The running build prints to another terminal, so there is no log file to follow.")
        build = build or latest()
        if not build:
            sys.exit("No build is running and there are no build logs. Add 'start' to begin one.")

    if options.once:
        build.tick(processes())
        time.sleep(1)
        build.tick(processes())
        print("\n".join(row[0] for row in render(build, 100, 15)))
        return
    build = curses.wrapper(watch, build)
    if build.running:
        print("The build is still running. Run the monitor again to watch it.")
    else:
        print(f"Build {build.state().lower()} after {duration(build.elapsed)}. Log: {build.log}")


if __name__ == "__main__":
    main()
