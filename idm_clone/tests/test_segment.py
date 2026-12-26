"""Segment download integrity tests.

A connection can die mid-body after a 200 response, and a server can ignore a
Range header outright. Both used to end with a "successful" but corrupt
segment, so they are pinned here.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.segment import Segment, SegmentDownloader


class FakeResp:
    def __init__(self, body, headers=None):
        self.status_code = 200
        self._body = body
        self.headers = headers or {}

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]


def _pattern(total, start=0):
    return bytes([65 + (i % 26) for i in range(start, total)])


class RangeAwareSession:
    """Behaves like a well-mannered server: honours Range, sends Content-Range."""

    def __init__(self, total):
        self.total = total
        self.calls = 0

    def get(self, url, headers=None, proxies=None, stream=None, timeout=None):
        self.calls += 1
        rng = (headers or {}).get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            return FakeResp(
                _pattern(self.total, start),
                {"Content-Range": f"bytes {start}-{self.total - 1}/{self.total}"},
            )
        return FakeResp(_pattern(self.total))


class RangeIgnoringSession:
    """Always replies from byte 0 and omits Content-Range."""

    def __init__(self, total, chunk=None):
        self.total = total
        self.chunk = chunk
        self.calls = 0

    def get(self, url, headers=None, proxies=None, stream=None, timeout=None):
        self.calls += 1
        return FakeResp(_pattern(self.chunk or self.total))


class TruncatingThenCompletingSession:
    """First response is short, later ones deliver the rest."""

    def __init__(self, total, first):
        self.total = total
        self.first = first
        self.calls = 0

    def get(self, url, headers=None, proxies=None, stream=None, timeout=None):
        self.calls += 1
        start = 0
        rng = (headers or {}).get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
        if self.calls == 1:
            return FakeResp(
                b"A" * self.first,
                {"Content-Range": f"bytes {start}-{self.total - 1}/{self.total}"},
            )
        return FakeResp(
            _pattern(self.total, start),
            {"Content-Range": f"bytes {start}-{self.total - 1}/{self.total}"},
        )


def run(session, total, start=0):
    """Download one segment and report (ok, bytes_downloaded, file_bytes)."""
    path = tempfile.mktemp()
    segment = Segment(id=0, start=start, end=total - 1)
    # Keep the failure paths fast: the real backoff sleeps 1+2+4+8+16 seconds.
    saved = SegmentDownloader.RETRY_DELAYS
    SegmentDownloader.RETRY_DELAYS = [0, 0, 0, 0, 0]
    try:
        ok = SegmentDownloader("http://x", segment, path, session).run()
        file_bytes = b""
        if os.path.exists(path):
            with open(path, "rb") as f:
                file_bytes = f.read()
        return ok, segment.downloaded, file_bytes
    finally:
        SegmentDownloader.RETRY_DELAYS = saved
        if os.path.exists(path):
            os.remove(path)


class TestSegmentIntegrity(unittest.TestCase):
    def test_complete_download(self):
        ok, downloaded, data = run(RangeAwareSession(1000), 1000)
        self.assertTrue(ok)
        self.assertEqual(downloaded, 1000)
        self.assertEqual(data, _pattern(1000))

    def test_large_segment(self):
        ok, downloaded, data = run(RangeAwareSession(65536), 65536)
        self.assertTrue(ok)
        self.assertEqual(downloaded, 65536)
        self.assertEqual(len(data), 65536)

    def test_mid_file_segment(self):
        # In in-place mode the segment writes at its offset in the target file.
        ok, downloaded, data = run(RangeAwareSession(2000), 2000, start=1000)
        self.assertTrue(ok)
        self.assertEqual(downloaded, 1000)
        self.assertEqual(data[1000:2000], _pattern(2000, 1000))

    def test_short_response_is_not_accepted_as_complete(self):
        # permanently short: must fail rather than claim success
        ok, downloaded, _data = run(RangeIgnoringSession(1000, chunk=300), 1000)
        self.assertFalse(ok)
        self.assertLess(downloaded, 1000)

    def test_short_response_then_remainder_is_resumed(self):
        ok, downloaded, data = run(TruncatingThenCompletingSession(1000, 300), 1000)
        self.assertTrue(ok)
        self.assertEqual(downloaded, 1000, "resume must not duplicate or drop bytes")
        # First 300 bytes came from the truncated first response; the remainder
        # must be resumed from offset 300 (no gap/duplication).
        self.assertEqual(len(data), 1000)
        self.assertEqual(data[300:320], _pattern(1000, 300)[:20])

    def test_range_ignoring_server_does_not_corrupt_the_file(self):
        # No Content-Range means the body starts at 0; in in-place mode this must
        # restart from segment start rather than corrupting offsets.
        ok, downloaded, data = run(RangeIgnoringSession(1000), 1000)
        self.assertTrue(ok)
        self.assertEqual(downloaded, 1000, "segment accounting must not double-count")
        self.assertEqual(data[:1000], _pattern(1000))

    def test_retry_budget_is_respected(self):
        session = RangeIgnoringSession(1000, chunk=300)
        ok, _downloaded, _data = run(session, 1000)
        self.assertFalse(ok)
        self.assertEqual(session.calls, 6, "MAX_RETRIES(5) + the first attempt")


if __name__ == "__main__":
    unittest.main()
