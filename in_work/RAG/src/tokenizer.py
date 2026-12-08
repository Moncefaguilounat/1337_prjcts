"""The one tokenizer of the project.

Both the chunks (at index time) and the questions (at search time) must go
through this exact function. Changing it changes both sides at once.
"""

import re
from typing import List

# A word is a run of letters (any language), digits and underscores.
_WORD = re.compile(r"\w+")

# A place inside one underscore-free piece where a new part starts:
#   - between a lowercase letter or digit and a capital: "Runner" in "ModelRunner".
#   - between two capitals when a lowercase letter follows: "Server" in "HTTPServer".
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

# Tokens shorter than this are dropped (for example "x", "i", "a").
MIN_TOKEN_LENGTH = 2

# Common English words that carry no meaning for search.
# Never add "not", "no" or "without" here. Never add Python keywords here.
STOPWORDS = frozenset({
    "the", "a", "an", "of", "to", "on", "at", "by", "are", "was", "were", "be",
    "how", "do", "does", "did", "i", "it", "this", "that", "these", "those",
    "we", "you", "they",
})


def _parts(word: str) -> List[str]:
    """Split one word into its lowercase parts.

    Args:
        word: One word with no spaces, for example "load_adapter" or "GPUModelRunner".

    Returns:
        The parts in order, for example ["load", "adapter"] or ["gpu", "model", "runner"].
        A plain word such as "adapter" gives a list with one item.
        An empty list is returned only when the word has no parts at all, such as "__".
    """
    parts: List[str] = []
    for piece in word.split("_"):
        if piece:
            parts.extend(_CAMEL_BOUNDARY.split(piece))
    return [part.lower() for part in parts if part]


def tokenize(text: str) -> List[str]:
    """Split text into lowercase word tokens.

    Args:
        text: Any text, for example a chunk of source code or a question.

    Returns:
        The tokens in order of appearance. An identifier with several parts
        (such as "load_adapter") gives the full identifier first, then its parts.
        Stopwords and tokens of one character are removed.
        An empty list if there are no tokens.
    """
    tokens: List[str] = []
    for word in _WORD.findall(text):
        parts = _parts(word)
        if len(parts) > 1:
            # A multi-part identifier: keep the whole name, then its parts.
            # Stopwords inside an identifier are kept.
            tokens.append(word.lower())
            tokens.extend(parts)
        elif parts and parts[0] not in STOPWORDS:
            tokens.append(parts[0])
    return [token for token in tokens if len(token) >= MIN_TOKEN_LENGTH]