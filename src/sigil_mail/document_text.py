"""Resource-bounded document text extraction. Input and output use pipes only."""

import io
import resource
import sys
import zipfile
import xml.etree.ElementTree as ET
import re


def extract(stream, mime):
    if mime == "application/pdf":
        from pypdf import PdfReader

        pdf = PdfReader(stream)
        for page in pdf.pages:
            yield page.extract_text()
        return
    with zipfile.ZipFile(stream) as archive:
        total = 0
        for item in archive.infolist():
            if not re.fullmatch(
                r"word/document.xml|ppt/slides/slide[0-9]+\.xml|xl/(sharedStrings|worksheets/sheet[0-9]+)\.xml",
                item.filename,
            ):
                continue
            total += item.file_size
            if total > 24 * 1024 * 1024:
                raise ValueError("Document too large")
            data = archive.read(item)
            if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\x00" in data:
                raise ValueError("Unsupported XML")
            for node in ET.fromstring(data).iter():
                if node.tag.rsplit("}", 1)[-1] in ("t", "v") and node.text:
                    yield node.text


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (192 * 1024 * 1024,) * 2)
    left = 250000
    for part in extract(io.BytesIO(sys.stdin.buffer.read(8388609)), sys.argv[1]):
        sys.stdout.write(part[:left] + "\n")
        left -= len(part) + 1
        if left <= 0:
            break
