from itertools import cycle
from math import ceil
from time import monotonic


class RoundRobin:
    def __init__(self, upstreams):
        self.upstreams = cycle(upstreams)

    def pick(self):
        return next(self.upstreams)


class FixedWindowRateLimiter:
    def __init__(self, requests, window_seconds):
        self.requests = requests
        self.window_seconds = window_seconds
        self.started_at = monotonic()
        self.window = 0
        self.counts = {}

    def admit(self, client_ip):
        """Count an admitted request or return the wait in seconds when denied."""
        elapsed = monotonic() - self.started_at
        window, time_in_window = divmod(elapsed, self.window_seconds)
        if window != self.window:
            self.window = window
            self.counts.clear()

        used = self.counts.get(client_ip, 0)
        if used >= self.requests:
            return ceil(self.window_seconds - time_in_window)

        self.counts[client_ip] = used + 1
        return None
