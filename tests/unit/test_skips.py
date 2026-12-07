"""tests/skips.py: suites skip on a laptop without their tools, but CI makes the skip a failure."""

from __future__ import annotations

import pytest

from skips import skip_or_fail


def test_skips_by_default(monkeypatch):
    monkeypatch.delenv("REQUIRE_X", raising=False)
    with pytest.raises(pytest.skip.Exception, match="x is missing"):
        skip_or_fail("x is missing", "REQUIRE_X")


def test_fails_when_ci_requires_the_suite(monkeypatch):
    monkeypatch.setenv("REQUIRE_X", "1")
    with pytest.raises(pytest.fail.Exception, match=r"x is missing \(REQUIRE_X=1\)"):
        skip_or_fail("x is missing", "REQUIRE_X")
