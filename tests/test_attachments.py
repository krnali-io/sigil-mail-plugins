import base64
import io
import unittest
import zipfile
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sigil_mail.attachments import listing, preview, PAGE, MAX_BYTES
from sigil_mail.mime import structure
from .fake_bridge import MIXED


def view(mime, data, offset=0):
    wire = base64.b64encode(data)
    return preview(
        dict(
            name="sample", mime=mime, encoding="BASE64", size=len(wire), charset="utf-8"
        ),
        wire,
        offset,
    )


class AttachmentPreview(unittest.TestCase):
    def test_structure_and_pages(self):
        node = structure(b"4 (UID 47 BODYSTRUCTURE " + MIXED + b")", 47)
        self.assertEqual(
            listing(node),
            [dict(index=1, name="secret.txt", mime="text/plain", encoded_bytes=80)],
        )
        doc = b"abc" * 5000
        self.assertEqual(view("text/plain", doc)["next_offset"], PAGE)
        self.assertEqual(view("text/plain", doc, PAGE)["text"], doc[PAGE:].decode())
        self.assertEqual(
            view("text/html", b"<script>bad()</script><p>ok</p>")["text"], "ok"
        )
        self.assertTrue(
            view("application/x-executable", b"data")["preview_unavailable"]
        )
        png = b"\x89PNG\r\n\x1a\nabc"
        self.assertEqual(base64.b64decode(view("image/png", png)["image_base64"]), png)
        with self.assertRaises(ValueError):
            view("application/pdf", b"A" * (MAX_BYTES + 1))

    def test_docx(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr(
                "word/document.xml", b"<doc><t>Invoice number</t><t>918</t></doc>"
            )
            z.writestr("word/vbaProject.bin", b"ignored")
        self.assertEqual(
            view(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                stream.getvalue(),
            )["text"],
            "Invoice number\n918",
        )

    def test_pdf(self):
        out = io.BytesIO()
        writer = PdfWriter()
        page = writer.add_blank_page(150, 150)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 10 Tf 10 100 Td (Invoice) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(content)
        writer.write(out)
        self.assertIn("Invoice", view("application/pdf", out.getvalue())["text"])
