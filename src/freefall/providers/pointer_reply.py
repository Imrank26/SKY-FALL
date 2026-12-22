"""Adapt compact vision replies only for an explicitly requested pointer action."""
import json
import re

_PAIR = re.compile(r"(click|move)\s*\[\s*(\d{1,4})\s*,\s*(\d{1,4})\s*\]", re.I)


def adapt(text, schema):
    verbs = schema.get("properties", {}).get("action", {}).get("enum", [])
    if not {"click", "move"}.intersection(verbs):
        return text
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    if isinstance(data, dict) and data.get("action") == "answer":
        data = data.get("text")
    match = _PAIR.fullmatch(data.strip()) if isinstance(data, str) else None
    if match and match[1].lower() in verbs:
        return json.dumps(dict(action=match[1].lower(),x=int(match[2]),y=int(match[3]),text="screen target"))
    return text


def spoken(text):
    if _PAIR.search(text) or re.search(r'"action"\s*:\s*"(?:click|move|type|scroll)"',text,re.I):
        return "I didn't act. Please name what to click or move to."
    return text
