"""Find the chunks that best match a question, using BM25.

The retriever only reads the index. It never changes the index, and it
never reads chunk text while it scores. Scores come from the saved tables.
"""

#BM25 is a method for giving a relevance score
#to each document based on the words in a search question.

#BM25 is a lexical retrieval method. It finds text that shares useful words with the query.

#BM25 rewards chunks that contain the query's important words, 
#gives more importance to rare words, limits the reward for repetition,
#and adjusts for chunk length


import logging
import math
from typing import Dict, List, Optional

from .models import MinimalSource
from .tokenizer import tokenize

DEFAULT_K = 10
MAX_K = 50
DEFAULT_K1 = 1.5
DEFAULT_B = 0.75
DEFAULT_BREADCRUMB_WEIGHT = 0.0

no_match_logger = logging.getLogger("retriever.no_match")


def check_k(k: int) -> None:
    """Raise ValueError if k is not a whole number from 1 to MAX_K.

    Args:
        k: The number of results the user asked for.

    Raises:
        ValueError: if k is not an int, is a bool, or is outside 1..MAX_K.
    """
    if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= MAX_K:
        raise ValueError(f"k must be a whole number from 1 to {MAX_K}, got {k!r}")


def query_words(question: str) -> List[str]:
    """Turn a question into a list of words, each word once.

    Args:
        question: The question text, as the user wrote it.

    Returns:
        The tokens of the question, in order of first appearance, with
        repeats removed. An empty list if no word is left after tokenizing.
    """
    words: List[str] = []
    for word in tokenize(question):
        if word not in words:
            words.append(word)
    return words




def rank(scores: Dict[int, float]) -> List[tuple]:
    """Sort chunks by score, highest first. Equal scores: lower chunk number first.

    Args:
        scores: A dictionary from chunk number to total points.

    Returns:
        A list of (chunk_number, score) pairs, best first.
    """
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))