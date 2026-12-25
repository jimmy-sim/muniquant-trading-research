"""One predeclared yes/no event for an offline alternative. No orders or I/O."""


class TriggerLog:
    """Record only validated flags, one per consecutive zero-based feed step.

    Supply None for a missing observation. A bad step or incomplete batch
    invalidates this comparison without affecting the selected strategy.
    """
    def __init__(self, steps):
        if type(steps) is not int or steps < 1:
            raise ValueError("Expected a positive horizon")
        self.steps = steps
        self._bits = bytearray()
        self._valid = True

    def observe(self, step, hit):
        if (type(step) is not int or step != len(self._bits) or step >= self.steps
                or type(hit) is not bool):
            self._valid = False
        if self._valid:
            self._bits.extend(b"1" if hit else b"0")

    def snapshot(self):
        """An unavailable observation must never become a negative signal."""
        if self._valid and len(self._bits) == self.steps:
            return self._bits.decode("ascii")
        return None


def trigger_indices(bits, steps):
    """Convert a complete snapshot to the replay's one-based decision indices."""
    if (type(steps) is not int or steps < 1 or type(bits) is not str
            or len(bits) != steps or set(bits) - {"0", "1"}):
        raise ValueError("Alternative comparison unavailable")
    return tuple(i for i, value in enumerate(bits, 1) if value == "1")
