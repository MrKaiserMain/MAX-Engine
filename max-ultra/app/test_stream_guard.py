"""Offline regression tests for bounded streaming independent of read boundaries."""
import io
import unittest

from stream_guard import StreamError, event_batches, events


class ChunkReader(io.BytesIO):
    def __init__(self, raw, width):
        super().__init__(raw)
        self.width = width

    def read1(self, size):
        return self.read(min(size, self.width))


class StreamGuardTests(unittest.TestCase):
    frame = b'data: x\n\n'

    def check_chunks(self, raw, expected, error=None, **limits):
        for width in range(1, len(raw) + 2):
            with self.subTest(width=width):
                seen = []
                stream = events(ChunkReader(raw, width), **limits)
                if error:
                    with self.assertRaisesRegex(StreamError, error):
                        seen.extend(stream)
                else:
                    seen.extend(stream)
                self.assertEqual(seen, expected)

    def test_exact_stream_limit(self):
        self.check_chunks(self.frame, [(self.frame, b'x')], total_limit=len(self.frame))

    def test_stream_overflow_after_valid_prefix(self):
        self.check_chunks(self.frame + b'extra', [(self.frame, b'x')],
                          'Stream byte limit', total_limit=len(self.frame))

    def test_stream_overflow_inside_next_frame(self):
        self.check_chunks(self.frame * 2, [(self.frame, b'x')],
                          'Stream byte limit', total_limit=len(self.frame) + 2)

    def test_oversized_line_after_valid_prefix(self):
        raw = self.frame + b'data: ' + b'x' * 20 + b'\n\n'
        self.check_chunks(raw, [(self.frame, b'x')], 'SSE event byte limit', event_limit=12)

    def test_oversized_unterminated_line_after_valid_prefix(self):
        raw = self.frame + b'data: ' + b'x' * 20
        self.check_chunks(raw, [(self.frame, b'x')], 'SSE event byte limit', event_limit=12)

    def test_exact_event_limit(self):
        self.check_chunks(self.frame * 2, [(self.frame, b'x')] * 2, event_limit=len(self.frame))

    def test_eof_at_limit_inside_frame(self):
        raw = self.frame + b'data: y'
        self.check_chunks(raw, [(self.frame, b'x')], 'Unterminated SSE event', total_limit=len(raw))

    def test_original_bytes_and_multiline_data(self):
        raw = b'\xef\xbb\xbf: comment\r\ndata: a\r\ndata:b\r\n\r\n'
        self.check_chunks(raw, [(raw, b'a\nb')])

    def test_no_read_ahead_after_valid_frame(self):
        reader = ChunkReader(self.frame * 2, len(self.frame))
        stream = event_batches(reader)
        self.assertEqual(next(stream), [(self.frame, b'x')])
        self.assertEqual(reader.tell(), len(self.frame))

    def test_readline_fallback(self):
        class LineReader:
            def __init__(self, raw):
                self.buffer = io.BytesIO(raw)

            def readline(self, size):
                return self.buffer.readline(size)

        self.assertEqual(list(events(LineReader(self.frame), total_limit=len(self.frame))),
                         [(self.frame, b'x')])

    def test_zero_and_negative_stream_limits(self):
        self.assertEqual(list(events(io.BytesIO(b''), total_limit=0)), [])
        self.check_chunks(self.frame, [], 'Stream byte limit', total_limit=0)
        self.check_chunks(self.frame, [], 'Stream byte limit', total_limit=-2)

    def test_deadline_checked_after_read(self):
        times = iter((0, 2))
        with self.assertRaisesRegex(StreamError, 'wall-time'):
            list(events(io.BytesIO(self.frame), deadline=1, clock=lambda: next(times)))


if __name__ == '__main__':
    unittest.main()
