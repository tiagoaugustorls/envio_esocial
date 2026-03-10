import re
from lxml import etree

def parse_xml_bytes(xml_bytes: bytes) -> etree._Element:
    parser = etree.XMLParser(remove_blank_text=False, recover=True, huge_tree=True, no_network=True)
    return etree.fromstring(xml_bytes, parser=parser)

def pretty_xml(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)

def strip_text_nodes(root: etree._Element) -> int:
    changed = 0
    for el in root.iter():
        if el.text is not None:
            nt = el.text.strip()
            if nt != el.text:
                el.text = nt
                changed += 1
        if el.tail is not None:
            nt = el.tail.strip()
            if nt != el.tail:
                el.tail = nt
                changed += 1
    return changed

def detect_event(root: etree._Element) -> str:
    if root.xpath("//*[local-name()='evtExpRisco']"):
        return "S2240"
    if root.xpath("//*[local-name()='evtMonit']"):
        return "S2220"
    return "UNKNOWN"

def set_xpath_text(root: etree._Element, xpath: str, value: str) -> bool:
    nodes = root.xpath(xpath)
    if not nodes:
        return False
    nodes[0].text = value
    return True
