"""Snapshot progress goes to stderr. Pipes and CI get regular lines."""

import shutil
import sys
import time


class Progress:
    def __init__(self, total, *, quiet=False, stream=None):
        self.stream = stream if stream is not None else sys.stderr
        self.quiet = quiet
        self.terminal = self.stream.isatty()
        self.total = total
        self.completed = 0
        self.started = time.monotonic()
        self.last = 0
        self.active = False

    def _write(self, line, *, transient=False):
        if self.quiet:
            return
        end = "\n"
        if self.terminal:
            width = max(1, shutil.get_terminal_size().columns - 1)
            line = line[:width]
            length = len(line)
            if self.active:
                line = "\r" + line.ljust(min(self.last, width))
            self.last = length
            if transient:
                end = ""
            self.active = transient
        print(line, file=self.stream, end=end, flush=True)

    def start(self, cached):
        self._write(f"Snapshot  0/{self.total}  ·  {cached} saved  ·  {self.total - cached} new")

    def searching(self, side, day):
        if self.terminal or not self.completed:
            self._write(
                f"Searching  {self.completed + 1}/{self.total}  ·  {day}  ·  {side}",
                transient=True,
            )

    def advance(self, side, day, cached):
        self.completed += 1
        # Write one line in a terminal and at most about 20 milestones to a log.
        step = max(1, (self.total + 19) // 20)
        if self.terminal or self.completed == self.total or self.completed % step == 0:
            self._write(
                f"Snapshot  {self.completed}/{self.total}  ·  {day}  ·  {side}"
                f"  ·  {cached} cached  ·  {self.completed - cached} new",
                transient=True,
            )

    def finish(self, stopped=False):
        elapsed = time.monotonic() - self.started
        state = "Stopped" if stopped else "Complete"
        self._write(f"{state}  {self.completed}/{self.total} searches  ·  {elapsed:.1f}s")
