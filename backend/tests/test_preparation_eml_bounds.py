"""Real EML parsing and local temporary-file guards; no database or network."""
from email import message_from_bytes
from email.message import EmailMessage
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.domain.preparation import clarifications as subject
from app.utils.email_parse import _decode_part_payload, _html_to_text


def single(payload, kind="plain", charset="utf-8"):
    return (f"Content-Type: text/{kind}; charset={charset}\n"
            "Content-Transfer-Encoding: 8bit\n\n").encode() + payload


def multipart(parts):
    return (b'Content-Type: multipart/mixed; boundary="bounds-test"\n\n'
            + b"".join(b"--bounds-test\n" + part + b"\n" for part in parts)
            + b"--bounds-test--\n")


def legacy_body(raw):
    plain = html = None
    for part in message_from_bytes(raw).walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        if part.get_content_type() == "text/plain" and plain is None:
            plain = _decode_part_payload(part)
        elif part.get_content_type() == "text/html" and html is None:
            html = _decode_part_payload(part)
    return plain if plain is not None else _html_to_text(html) if html is not None else ""


class EmlBoundsTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.root = Path(temporary).resolve()
        self.storage = self.root / "canonical"
        self.storage.mkdir()
        self.path = self.storage / "original.eml"
        self.inbound = SimpleNamespace(id=18, client_id=7, raw_storage_path=str(self.path))
        self.db = Mock()
        self.db.get.return_value = self.inbound
        self.enterContext(patch.object(subject, "get_imap_storage_dir", return_value=self.storage))

    def read(self, raw):
        self.path.write_bytes(raw)
        return subject._verified_inbound(self.db, 7, 18)

    def rejected(self, raw, error="inbound_body_size_invalid"):
        with self.assertRaises(subject.packages.DeclarationAttachmentValidationError) as caught:
            self.read(raw)
        self.assertEqual(caught.exception.errors, [error])

    def test_legacy_sized_eml_with_attachment_preserves_body_and_hash(self):
        body = "Sąskaita ir krovinio aprašymas.\nAntroji eilutė."
        parts = [single(body.encode()),
                 b'Content-Type: application/octet-stream\nContent-Disposition: attachment\n\n']
        raw = multipart(parts)
        parts[-1] += b"x" * (1_283_438 - len(raw))
        raw = multipart(parts)
        self.assertEqual(len(raw), 1_283_438)
        source = self.read(raw)
        self.assertEqual(source["body"], legacy_body(raw))
        self.assertEqual(source["body_sha256"], sha256(legacy_body(raw).encode()).hexdigest())
        self.assertEqual(source["raw_eml_sha256"], sha256(raw).hexdigest())

    def test_exact_raw_limit_with_small_body_is_accepted(self):
        raw = multipart([single(b"body"), b"Content-Type: application/octet-stream\n\nx"])
        raw = raw.replace(b"\nx\n--bounds-test--", b"\n" + b"x" *
                          (subject.MAX_EML_BYTES - len(raw) + 1) + b"\n--bounds-test--")
        self.assertEqual(len(raw), subject.MAX_EML_BYTES)
        self.assertEqual(self.read(raw)["body"], "body")

    def test_full_nine_attachment_package_preserves_original_and_body_hash(self):
        message = EmailMessage()
        message["From"] = "sender@example.invalid"
        message["To"] = "intake@example.invalid"
        message.set_content("Pilnas dokumentų paketas.\nSąskaitos ir nuotraukos.")
        for index in range(9):
            message.add_attachment(bytes([index]) * (384 * 1024),
                                   maintype="application", subtype="octet-stream",
                                   filename=f"attachment-{index}.pdf")
        raw = message.as_bytes()
        self.assertGreater(len(raw), 2 * 1024 * 1024)
        source = self.read(raw)
        self.assertEqual(source["body"], legacy_body(raw))
        self.assertEqual(source["body_sha256"], sha256(legacy_body(raw).encode()).hexdigest())
        self.assertEqual(source["raw_eml_sha256"], sha256(raw).hexdigest())
        self.assertEqual(self.path.read_bytes(), raw)

    def test_parser_stops_allocating_nodes_at_part_budget(self):
        allocated = []
        create = subject.BytesFeedParser._new_message

        def counted(parser):
            allocated.append(len(parser._msgstack))
            return create(parser)

        with patch.object(subject.BytesFeedParser, "_new_message", counted):
            self.rejected(multipart([single(b"body")] * (subject.MAX_MIME_PARTS + 1000)))
        self.assertEqual(len(allocated), subject.MAX_MIME_PARTS)

    def test_header_line_bomb_is_rejected_before_parser_creation(self):
        for newline in (b"\n", b"\r", b"\r\n"):
            with self.subTest(newline=newline):
                raw = (b"X:" + newline) * (subject.MAX_EML_PHYSICAL_LINES + 1)
                with patch.object(subject, "_BoundedEmlParser", side_effect=AssertionError("no parser")):
                    self.rejected(raw)

    def test_exact_physical_line_budget_accepts_package_without_hash_changes(self):
        raw = multipart([single(b"body"),
                         b"Content-Type: application/octet-stream\n\nignored"])
        raw = raw.replace(b"ignored", b"\n" * (subject.MAX_EML_PHYSICAL_LINES - raw.count(b"\n")))
        self.assertEqual(raw.count(b"\n"), subject.MAX_EML_PHYSICAL_LINES)
        source = self.read(raw)
        self.assertEqual(source["body"], "body")
        self.assertEqual(source["raw_eml_sha256"], sha256(raw).hexdigest())

    def test_unterminated_last_line_counts_toward_budget(self):
        with patch.object(subject, "_BoundedEmlParser", side_effect=AssertionError("no parser")):
            self.rejected(b"X:\n" * subject.MAX_EML_PHYSICAL_LINES + b"X:")

    def test_embedded_message_depth_stops_before_body_decoding(self):
        raw = single(b"body")
        for _ in range(subject.MAX_MIME_DEPTH + 10):
            raw = b"Content-Type: message/rfc822\n\n" + raw
        with patch.object(subject, "_decode_part_payload", side_effect=AssertionError("no decode")):
            self.rejected(raw)

    def test_mime_budget_edges_accept_exact_count_and_depth(self):
        self.assertEqual(self.read(multipart([single(b"body")] *
                         (subject.MAX_MIME_PARTS - 1)))["body"], "body")
        raw = single(b"body")
        for _ in range(subject.MAX_MIME_DEPTH):
            raw = b"Content-Type: message/rfc822\n\n" + raw
        self.assertEqual(self.read(raw)["body"], "body")

    def test_raw_over_limit_is_rejected_before_parser(self):
        with patch.object(subject, "_body_from_eml", side_effect=AssertionError("must not parse")):
            self.rejected(b"x" * (subject.MAX_EML_BYTES + 1), "inbound_raw_eml_size_invalid")

    def test_plain_transfer_decoded_bytes_over_limit_are_rejected(self):
        self.rejected(single(b"x" * (subject.MAX_BODY_BYTES + 1)))

    def test_html_over_limit_is_rejected_before_conversion(self):
        with patch.object(subject, "_html_to_text", side_effect=AssertionError("must not convert")):
            self.rejected(single(b"x" * (subject.MAX_BODY_BYTES + 1), "html"))

    def test_charset_expansion_is_bounded_for_plain_and_html(self):
        for kind in ("plain", "html"):
            with self.subTest(kind=kind):
                self.rejected(single(b"\xe9" * (subject.MAX_BODY_BYTES // 2 + 1), kind, "iso-8859-1"))

    def test_invalid_utf8_replacement_expansion_is_bounded(self):
        self.rejected(single(b"\xff" * (subject.MAX_BODY_BYTES // 3 + 1)))

    def test_html_entity_expansion_is_bounded_after_conversion(self):
        self.rejected(single(b"&nGt;" * 180_000, "html"))

    def test_exact_plain_body_limit_is_accepted_without_truncation(self):
        expected = "x" * subject.MAX_BODY_BYTES
        self.assertEqual(self.read(single(expected.encode()))["body"], expected)

    def test_plain_priority_and_first_body_semantics_are_unchanged(self):
        for raw in (single(b"<p>Example &amp; body</p>", "html"),
                    multipart([single(b"first"), single(b"second")]),
                    multipart([single(b"x" * (subject.MAX_BODY_BYTES + 1), "html"), single(b"plain")]),
                    multipart([b"Content-Type: text/plain\nContent-Disposition: attachment\n\nignored",
                               single(b"selected")])):
            with self.subTest(size=len(raw)):
                self.assertEqual(self.read(raw)["body"], legacy_body(raw))

    def test_part_count_and_depth_are_bounded(self):
        self.rejected(multipart([single(b"body")] * subject.MAX_MIME_PARTS))
        raw = single(b"body")
        for depth in range(subject.MAX_MIME_DEPTH + 1):
            boundary = f"depth-{depth}".encode()
            raw = (b'Content-Type: multipart/mixed; boundary="' + boundary + b'"\n\n--'
                   + boundary + b"\n" + raw + b"\n--" + boundary + b"--\n")
        self.rejected(raw)

    def test_foreign_client_is_rejected_before_storage_lookup(self):
        self.inbound.client_id = 8
        with patch.object(subject, "get_imap_storage_dir", side_effect=AssertionError("no storage")):
            with self.assertRaises(subject.packages.DeclarationAttachmentAccessError):
                subject._verified_inbound(self.db, 7, 18)

    def test_outside_storage_path_is_rejected(self):
        outside = self.root / "outside.eml"
        outside.write_bytes(single(b"outside"))
        self.inbound.raw_storage_path = str(outside)
        with self.assertRaises(subject.packages.DeclarationAttachmentValidationError) as caught:
            subject._verified_inbound(self.db, 7, 18)
        self.assertEqual(caught.exception.errors, ["inbound_raw_eml_unsafe_or_missing"])

    def test_symlink_to_existing_original_is_rejected(self):
        target = self.storage / "target.eml"
        target.write_bytes(single(b"original"))
        try:
            self.path.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"symlink unavailable: {exc}")
        with self.assertRaises(subject.packages.DeclarationAttachmentValidationError) as caught:
            subject._verified_inbound(self.db, 7, 18)
        self.assertEqual(caught.exception.errors, ["inbound_raw_eml_unsafe_or_missing"])


if __name__ == "__main__":
    unittest.main()
