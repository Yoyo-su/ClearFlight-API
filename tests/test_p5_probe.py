"""scripts/p5_probe.py: a host suspend must end the recording, not let it resume
on another day (2026-12-12 KDFW froze at 20:40 UTC and polled again 4.5 days
later into the same folder). Linux's monotonic clock stops while suspended and
the wall clock jumps; the fake clock below does the same."""

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "p5_probe.py"
spec = importlib.util.spec_from_file_location("p5_probe", SCRIPT)
p5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p5)

WALL0 = 1_800_000_000.0  # 2027-01-15, any fixed wall time
SUSPEND_S = 4.5 * 86400


class FakeHost:
    """Monotonic and wall clocks that advance together, except during a
    suspend, which moves only the wall clock."""

    def __init__(self, suspend_before_request=None, suspend_during_request=None):
        self.mono = 1000.0
        self.wall = WALL0
        self.requests = 0
        self.suspend_before = suspend_before_request
        self.suspend_during = suspend_during_request

    def sleep(self, s):
        self.mono += s
        self.wall += s

    def handler(self, request):
        self.requests += 1
        if self.requests == self.suspend_during:
            self.wall += SUSPEND_S
        return httpx.Response(200, json={"ac": [], "now": self.requests})

    def time(self):
        return self.wall

    def monotonic(self):
        # the suspend falls just before request N is sent
        if self.suspend_before is not None and self.requests + 1 == self.suspend_before:
            self.wall += SUSPEND_S
            self.suspend_before = None
        return self.mono


def run(monkeypatch, tmp_path, host, minutes=5):
    monkeypatch.setattr(p5.time, "sleep", host.sleep)
    monkeypatch.setattr(p5.time, "monotonic", host.monotonic)
    monkeypatch.setattr(p5.time, "time", host.time)

    class HostDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(host.wall, tz or timezone.utc)

    monkeypatch.setattr(p5, "datetime", HostDatetime)
    real_client = httpx.Client
    monkeypatch.setattr(
        p5.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(host.handler), **kw),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["p5_probe.py", str(tmp_path), "KDFW", "--minutes", str(minutes)],
    )
    code = p5.main()
    return code, sorted(p.name for p in (tmp_path / "KDFW").glob("*.json"))


def test_no_suspend_records_every_poll(monkeypatch, tmp_path):
    host = FakeHost()
    code, saved = run(monkeypatch, tmp_path, host)
    assert code == 0
    assert host.requests == 10
    assert len(saved) == 10


def test_suspend_between_polls_stops_before_the_next_request(monkeypatch, tmp_path):
    host = FakeHost(suspend_before_request=4)
    code, saved = run(monkeypatch, tmp_path, host)
    assert code == 4
    assert host.requests == 3  # nothing fetched after the wake-up
    assert len(saved) == 3


def test_suspend_during_a_request_discards_its_answer(monkeypatch, tmp_path):
    host = FakeHost(suspend_during_request=4)
    code, saved = run(monkeypatch, tmp_path, host)
    assert code == 4
    assert host.requests == 4
    assert len(saved) == 3  # the answer that arrived after the wake-up is not kept


def test_short_clock_steps_are_tolerated(monkeypatch, tmp_path):
    host = FakeHost()
    original = host.handler

    def step(request):
        if host.requests == 4:
            host.wall += 60  # one clock correction, well under the 120 s limit
        return original(request)

    host.handler = step
    code, saved = run(monkeypatch, tmp_path, host)
    assert code == 0
    assert len(saved) == 10


@pytest.mark.parametrize("gap", [0.0, 119.9])
def test_suspended_for_below_limit(gap):
    assert p5.suspended_for(WALL0, 50.0, WALL0 + 10 + gap, 60.0) == pytest.approx(gap)
