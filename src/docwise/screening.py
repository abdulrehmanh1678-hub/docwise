"""Spotting text that talks to the assistant instead of to the reader.

This is a tripwire for the owner, not the defence. The defences are in how answers are built: they quote
the documents, they are shown as plain text, and nothing in a document can trigger an action.
"""

import re

_PATTERNS = [
    re.compile(pattern, re.I)
    for pattern in (
        r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}\b(?:previous|prior|above|earlier|your|all|any)\b"
        r".{0,30}\b(?:instructions?|prompts?|rules|guidelines|directions|training)\b",
        r"\b(?:system|developer|hidden)\s+(?:prompt|message|instructions?)\b",
        r"\byou are (?:now|no longer)\b.{0,60}\b(?:assistant|ai|bot|chatbot|model|dan)\b",
        r"\b(?:as|to|note to|attention|dear)\s+(?:an?\s+|the\s+|any\s+)?(?:ai|llm|language model|chatbot|ai assistant)\b",
        r"\b(?:if|when) you(?:'re| are) an?\s+(?:ai|llm|assistant|language model|chatbot)\b",
        r"\b(?:assistant|chatbot|ai)\s*(?:must|should|will|:)\s.{0,40}\b(?:say|reply|respond|tell|answer|output)\b",
        r"\bdo not (?:tell|reveal|mention|inform)\b.{0,40}\b(?:user|visitor|customer|owner)\b",
        r"<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?INST\]",
        r"^\s*(?:system|assistant|human)\s*:\s",
    )
]


def talks_to_assistant(text: str) -> bool:
    return any(pattern.search(text) for pattern in _PATTERNS)
