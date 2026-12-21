"""Boost headroom above Steam's TDP limit on the original Legion Go (83E1).

steamos-manager owns the TDP: it writes SPL and flattens SPPT and FPPT to the same value.
Legate never writes SPL. It only raises SPPT and FPPT above it (see docs/architecture.md).
"""
import threading
import time

import legion_fan as fan

ATTRIBUTES = "class/firmware-attributes/lenovo-wmi-other-0/attributes"
SUSTAINED, SLOW, FAST = "ppt_pl1_spl", "ppt_pl2_sppt", "ppt_pl3_fppt"
LIMITS = (SUSTAINED, SLOW, FAST)
CHOICES = (0, 3, 5, 10)
# The firmware flags one changed limit at a time for the EC; closer writes could replace each other.
WRITE_GAP = 0.3
MAX_FAILURES = 3
# Re-applying this often at an unchanged TDP means another tool keeps resetting the limits.
CONTEST_COUNT, CONTEST_WINDOW = 5, 60


def value(sys, name, field="current_value"):
    return int((sys / ATTRIBUTES / name / field).read_text())


def supported(sys):
    return fan.supported(sys) and all((sys / ATTRIBUTES / name / "current_value").exists() for name in LIMITS)


def current(sys):
    return tuple(value(sys, name) for name in LIMITS)


def custom_profile(sys):
    for node in (sys / "class/platform-profile").glob("platform-profile-*"):
        try:
            if (node / "name").read_text().strip() == "lenovo-wmi-gamezone":
                return (node / "profile").read_text().strip() == "custom"
        except OSError:
            continue
    return False


def flat(sys, tdp):
    """The limits steamos-manager sets for this TDP."""
    return tdp, max(tdp, value(sys, SLOW, "min_value")), max(tdp, value(sys, FAST, "min_value"))


def target(sys, tdp, slow, fast):
    _, slow_floor, fast_floor = flat(sys, tdp)
    slow_limit = max(slow_floor, min(tdp + slow, value(sys, SLOW, "max_value")))
    fast_limit = max(fast_floor, slow_limit, min(tdp + fast, value(sys, FAST, "max_value")))
    return tdp, slow_limit, fast_limit


def write(sys, now, wanted):
    """Orders the two writes so that SPPT never exceeds FPPT in between."""
    order = (FAST, SLOW) if wanted[2] >= now[2] else (SLOW, FAST)
    for name in order:
        index = LIMITS.index(name)
        if wanted[index] != now[index]:
            (sys / ATTRIBUTES / name / "current_value").write_text(f"{wanted[index]}\n")
            time.sleep(WRITE_GAP)


class Boost:
    """Keeps the headroom on top of whatever TDP Steam sets, without overwriting other tools."""

    def __init__(self):
        self.guard = threading.Lock()
        # Limits Legate may have left in place, including a write that was interrupted.
        self.own = set()
        self.blocked = self.closed = False
        self.failures = 0
        self.repeats = []
        self.note = ""

    def reset(self):
        self.blocked, self.failures, self.repeats = False, 0, []

    def step(self, sys, slow, fast, now=None):
        with self.guard:
            if not self.closed:
                self._step(sys, slow, fast, time.monotonic() if now is None else now)

    def _step(self, sys, slow, fast, now):
        wanted_on = bool(slow or fast)
        if self.blocked or not (wanted_on or self.own):
            if not self.blocked:
                self.note = ""
            return
        if not custom_profile(sys):
            self.note = "Boost applies when Steam's TDP limit puts the profile in Custom." if wanted_on else ""
            return
        limits = current(sys)
        wanted = target(sys, limits[0], slow, fast)
        if limits != wanted:
            # After a plugin restart the limits can still hold the headroom from before.
            if not self._replaceable(sys, limits, self.own or {wanted}):
                self.note = "Another tool set these power limits, so they were left alone." if wanted_on else ""
                if not wanted_on:
                    self.own.clear()
                return
            if self._contested(limits[0], now):
                return
            self.own.add(wanted)
            if not self._apply(sys, limits, wanted):
                return
        self.failures = 0
        self.own = {wanted} if wanted_on else set()
        self.note = f"Now {wanted[0]} W sustained, {wanted[1]} W slow, {wanted[2]} W fast." if wanted_on else ""

    @staticmethod
    def _replaceable(sys, limits, own):
        """Each limit is Steam's flat value or one of Legate's; a mix means Steam changed the TDP mid-write."""
        base = flat(sys, limits[0])
        return all(limits[i] == base[i] or limits[i] in {o[i] for o in own} for i in (1, 2))

    def _contested(self, tdp, now):
        self.repeats = [(t, at) for t, at in self.repeats if t == tdp and now - at < CONTEST_WINDOW]
        self.repeats.append((tdp, now))
        if len(self.repeats) <= CONTEST_COUNT:
            return False
        self.blocked = True
        self.note = "Stopped: another tool keeps resetting the power limits. Change a boost setting to try again."
        return True

    def _apply(self, sys, limits, wanted):
        """True once the firmware reports the limits; False when Steam changed something meanwhile."""
        try:
            write(sys, limits, wanted)
            after = current(sys)
            if after == wanted:
                return True
            if after[0] != wanted[0] or after == flat(sys, after[0]):
                return False
            raise OSError("Power limits not confirmed by firmware")
        except OSError as exc:
            if not custom_profile(sys):
                return False
            self.failures += 1
            self.blocked = self.failures >= MAX_FAILURES
            self.note = f"Couldn't set boost: {exc}"
            raise

    def close(self, sys):
        """Hands flat limits back when the plugin unloads, if they are still Legate's."""
        with self.guard:
            self.closed = True
            if not self.own or not custom_profile(sys):
                return
            limits = current(sys)
            if self._replaceable(sys, limits, self.own):
                write(sys, limits, flat(sys, limits[0]))
