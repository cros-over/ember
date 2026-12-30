import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "build"))

from monitor import Build, Progress, Reference, duration, render, seconds


def log(count, total, pace):
    yield b"ninja: Entering directory `out/Test'"
    for index in range(1, count + 1):
        hours, rest = divmod(index * pace, 3600)
        stamp = f"{hours}h{rest // 60}m{rest % 60:05.2f}s".encode()
        yield b"[%d/%d] %s F CXX obj/%d.o" % (index, total, stamp, index)


class MonitorTests(unittest.TestCase):
    def write(self, lines):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "test-build.log"
        path.write_bytes(b"\n".join(lines) + b"\n")
        return path

    def test_times(self):
        self.assertEqual(seconds("2h5m40.77s"), 7540.77)
        self.assertEqual(seconds("30.95s"), 30.95)
        self.assertEqual(duration(3 * 3600 + 59 * 60 + 12), "3h 59m 12s")

    def test_steady_estimate(self):
        progress = Progress()
        for line in log(600, 1000, 2):
            progress.feed(line)
        self.assertEqual((progress.done, progress.total), (600, 1000))
        self.assertAlmostEqual(progress.remaining(), 800, delta=5)

    def test_reference_accounts_for_slow_steps(self):
        slow = [b"Entering directory", *list(log(2000, 4000, 1))[1:]]
        for index in range(2001, 4001):
            at = 2000 + (index - 2000) * 9
            slow.append(b"[%d/4000] %dm%d.00s F CXX obj/%d.o" % (index, at // 60, at % 60, index))
        lines = list(log(2000, 4000, 1))
        progress = Progress()
        for line in lines:
            progress.feed(line)
        self.assertAlmostEqual(progress.remaining(), 2000, delta=20)
        progress.choose([Reference(self.write(slow))])
        progress.replay(lines)
        self.assertAlmostEqual(progress.remaining(), 18000, delta=900)

    def test_finished_logs(self):
        for text, state in ((b"9.10s Build Succeeded: 5 steps - 1.00/s", "DONE"),
                            (b"9.10s Build Failure: 3 done, 1 failed, 1 remaining - 1.00/s", "FAILED")):
            build = Build(self.write([*log(5, 5, 1), text]))
            build.tick({})
            self.assertEqual(build.state(), state)
            self.assertEqual(int(build.elapsed), 9)

    def test_layout_fits_any_size(self):
        build = Build(self.write([*log(50, 100, 1), b"\x1b[31mx.cc: error: " + b"long " * 100]))
        for width, height in ((100, 15), (200, 50), (60, 10), (30, 8), (10, 2)):
            rows = render(build, width, height)
            self.assertEqual(len(rows), height)
            self.assertEqual({len(row[0]) for row in rows}, {width})
        self.assertTrue(any(row[2] for row in render(build, 100, 15)))


if __name__ == "__main__":
    unittest.main()
