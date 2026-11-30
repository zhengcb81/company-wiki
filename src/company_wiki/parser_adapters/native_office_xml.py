"""Native Office XML decoding, loaded only for the selected Office format."""

from collections.abc import Callable
from typing import Any, Literal


class NativeOfficeXmlError(ValueError):
    """The native XML input failed a syntax or resource check."""

    def __init__(
        self, reason: Literal["syntax", "doctype", "depth", "elements"], message: str,
    ) -> None:
        super().__init__(message)
        self.reason = reason


def read_native_office_xml(
    data: bytes, *, walk_limits: tuple[int, int] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> Any:
    """Read an OOXML part without resolving entities, external resources or DTDs."""
    from lxml import etree  # optional-sdk: lxml

    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False,
    )
    try:
        root = etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError as error:
        raise NativeOfficeXmlError("syntax", "invalid office XML") from error
    if root.getroottree().docinfo.doctype:
        raise NativeOfficeXmlError("doctype", "office XML doctype is unsupported")

    if walk_limits is not None:
        max_depth, max_elements = walk_limits
        depth = count = 0
        for event, _node in etree.iterwalk(root, events=("start", "end")):
            if checkpoint is not None:
                checkpoint()
            if event == "start":
                depth += 1
                count += 1
                if depth > max_depth:
                    raise NativeOfficeXmlError("depth", "office XML depth limit exceeded")
                if count > max_elements:
                    raise NativeOfficeXmlError("elements", "office XML element limit exceeded")
            else:
                depth -= 1
    return root
