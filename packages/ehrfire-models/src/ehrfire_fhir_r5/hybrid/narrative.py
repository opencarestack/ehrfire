"""Conservative passive XHTML input; preview always emits escaped text only."""

import html
import xml.etree.ElementTree as ET

NAMESPACE = "{http://www.w3.org/1999/xhtml}"
PASSIVE = {
    "div",
    "p",
    "span",
    "br",
    "strong",
    "em",
    "b",
    "i",
    "u",
    "s",
    "sub",
    "sup",
    "ul",
    "ol",
    "li",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "th",
    "td",
    "caption",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "pre",
    "code",
    "hr",
}


def _bounded(div):
    if not isinstance(div, str) or len(div.encode("utf-8")) > 256_000:
        raise ValueError("Invalid or overlarge narrative")


def validate_narrative(div: str) -> None:
    """Narrower than full FHIR XHTML: no links, images, CSS or active attributes."""
    _bounded(div)
    # Reject declarations/entities/processing instructions before any XML parsing.
    if "<!" in div or "<?" in div:
        raise ValueError("Narrative declarations/entities are not supported")
    try:
        root = ET.fromstring(div)  # noqa: S314 - bounded text, DTD/entities/PIs denied above
    except ET.ParseError as exc:
        raise ValueError("Invalid narrative XHTML") from exc
    if root.tag != NAMESPACE + "div" or not "".join(root.itertext()).strip():
        raise ValueError("Narrative requires a nonempty XHTML div")
    stack = [(root, 0)]
    while stack:
        element, depth = stack.pop()
        if depth > 64 or element.tag not in {NAMESPACE + name for name in PASSIVE}:
            raise ValueError("Unsupported narrative element/depth")
        if any(
            key not in {"lang", "{http://www.w3.org/XML/1998/namespace}lang"}
            for key in element.attrib
        ):
            raise ValueError("Unsupported narrative attribute")
        stack.extend((child, depth + 1) for child in element)


def render_escaped_narrative(div: str) -> str:
    """Even rejected input can only be displayed as escaped diagnostic text."""
    _bounded(div)
    return html.escape(div, quote=True)
