"""Synthetic bounded stdin regressions; no database, originals or model runtime."""
import io
import unittest
from unittest.mock import patch

from app.domain.declarations import attachment_pdf_worker as worker


class RecordingStream(io.BytesIO):
    def __init__(self, value, short_read=None):
        super().__init__(value)
        self.requests = []
        self.short_read = short_read

    def read(self, size):
        self.requests.append(size)
        if self.short_read is not None:
            size = min(size, self.short_read)
        return super().read(size)


class AttachmentPdfInputTests(unittest.TestCase):
    def test_production_input_limit_remains_fifteen_mib(self):
        self.assertEqual(worker.MAX_BYTES, 15 * 1024 * 1024)

    def test_tiny_pdf_never_requests_the_full_input_limit(self):
        data = b'%PDF-1.4\nsynthetic small input\n%%EOF\n'
        stream = RecordingStream(data)
        self.assertEqual(worker._read_bounded(stream), data)
        self.assertTrue(all(0 < size <= 64 * 1024 for size in stream.requests))

    def test_short_reads_are_not_mistaken_for_end_of_stream(self):
        data = b'%PDF-' + b'synthetic' * 100
        stream = RecordingStream(data, short_read=7)
        self.assertEqual(worker._read_bounded(stream), data)
        self.assertGreater(len(stream.requests), 2)

    def test_exact_limit_is_accepted_only_after_checking_eof(self):
        limit = 64 * 1024 + 7
        stream = RecordingStream(b'x' * limit)
        with patch.object(worker, 'MAX_BYTES', limit):
            self.assertEqual(len(worker._read_bounded(stream)), limit)
        self.assertEqual(stream.requests, [64 * 1024, 8, 1])

    def test_pdf_with_trailing_overflow_is_rejected_after_at_most_limit_plus_one(self):
        limit = 64 * 1024 + 7
        prefix = b'%PDF-1.4\nsynthetic\n%%EOF\n'
        stream = RecordingStream(prefix + b' ' * (limit + 100 - len(prefix)))
        with patch.object(worker, 'MAX_BYTES', limit):
            with self.assertRaisesRegex(ValueError, 'pdf_size_limit'):
                worker._read_bounded(stream)
        self.assertEqual(stream.tell(), limit + 1)
        self.assertTrue(all(0 < size <= 64 * 1024 for size in stream.requests))


if __name__ == '__main__':
    unittest.main()
