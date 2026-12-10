"""Handle literal XML 1.0 control bytes in Qualys vulnerability request bodies."""

# Standard Python Libraries
from typing import BinaryIO
from uuid import uuid4

# Third-Party Libraries
from lxml import etree  # nosec B410

_ALLOWED_BYTES = b"\t\n\r" + bytes(range(32, 256))
_RESULTS = ("WAS_WEBAPP_REPORT", "RESULTS")
_BODY_PATH = (
    "VULNERABILITY_LIST",
    "VULNERABILITY",
    "PAYLOADS",
    "PAYLOAD",
    "REQUEST",
    "BODY",
)
_REQUEST_BODIES = {
    _RESULTS + _BODY_PATH,
    _RESULTS + ("WEB_APPLICATION",) + _BODY_PATH,
}


class RequestBodyReader:
    """Mark forbidden bytes for strict XML parsing and validate every replacement.

    The XML parser determines placement, including CDATA and split read boundaries.
    A per-reader marker distinguishes replacements from literal payload escapes.
    A document is accepted only if every marker was consumed as request-body text.
    """

    def __init__(self, source: BinaryIO, size_limit: int | None = None) -> None:
        """Wrap the source without modifying it or taking ownership of the file."""
        self.source = source
        self.size_limit = size_limit
        self.marker = uuid4().hex
        self.pending = 0
        self.size = 0
        self.wide_encoding = False

    def read(self, size: int) -> bytes:
        """Tag literal illegal bytes, leaving wide-character XML to the parser."""
        chunk = self.source.read(size)
        if not self.size:
            self.wide_encoding = b"\x00" in chunk[:4] or chunk.startswith(
                (b"\xff\xfe", b"\xfe\xff")
            )
        if not self.wide_encoding:
            controls = chunk.translate(None, _ALLOWED_BYTES)
            self.pending += len(controls)
            for value in set(controls):
                replacement = f"{self.marker}\\x{value:02X}".encode("ascii")
                chunk = chunk.replace(bytes([value]), replacement)
        self.size += len(chunk)
        if self.size_limit is not None and self.size > self.size_limit:
            raise ValueError("Qualys report XML exceeds the in-memory safety limit.")
        return chunk

    def body_text(self, element) -> str | None:
        """Remove markers from verified BODY text, retaining visible hex escapes."""
        text = element.text or ""
        count = text.count(self.marker)
        if not count:
            return None
        ancestors = list(element.iterancestors())
        path = tuple(etree.QName(node).localname for node in reversed(ancestors))
        if path + (etree.QName(element).localname,) not in _REQUEST_BODIES:
            return None
        self.pending -= count
        return text.replace(self.marker, "")

    def validate(self) -> None:
        """Reject controls in markup, attributes, comments, or other XML fields."""
        if self.pending:
            raise etree.XMLSyntaxError(
                "Invalid control byte outside vulnerability request-body text.", 9, 0, 0
            )
