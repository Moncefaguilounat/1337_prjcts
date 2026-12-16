"""Find the chunks that best match a question, using BM25.

The retriever only reads the index. It never changes the index, and it
never reads chunk text while it scores. Scores come from the saved tables.
"""

import logging
import math
from typing import Dict, List, Optional

from .models import MinimalSource
from .tokenizer import tokenize

DEFAULT_K = 10
MAX_K = 50
DEFAULT_K1 = 1.5
DEFAULT_B = 0.75
DEFAULT_BREADCRUMB_WEIGHT = 0.5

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


def idf(doc_freq: int, chunk_count: int) -> float:
    """Return how rare a word is. Rare words give bigger numbers.

    Args:
        doc_freq: How many chunks contain the word (df).
        chunk_count: How many chunks the index has in total (N).

    Returns:
        ln(1 + (N - df + 0.5) / (df + 0.5)). Always above 0 when df is at most N.
    """
    return math.log(1 + (chunk_count - doc_freq + 0.5) / (doc_freq + 0.5))


def term_score(
    tf: int,
    chunk_length: int,
    average_length: float,
    word_idf: float,
    k1: float,
    b: float,
) -> float:
    """Return the BM25 points one word gives one chunk.

    Args:
        tf: How many times the word appears in the chunk. At least 1.
        chunk_length: How many words the chunk has after tokenizing.
        average_length: The average chunk length over the whole index.
        word_idf: The IDF of the word, from idf().
        k1: Controls how fast repeated words stop adding points.
        b: Controls how much the length of the chunk matters, from 0 to 1.

    Returns:
        One number. Bigger means a better match for this word.
    """
    if average_length > 0:
        norm = (1 - b) + b * (chunk_length / average_length)
    else:
        norm = 1.0
    return word_idf * tf * (k1 + 1) / (tf + k1 * norm)


def score_table(
    words: List[str],
    table: Dict[str, Dict[str, int]],
    lengths: List[int],
    average_length: float,
    chunk_count: int,
    k1: float,
    b: float,
) -> Dict[int, float]:
    """Add up the BM25 points of every question word, for each chunk.

    Args:
        words: The question words, from query_words.
        table: A word table from the index (corpus_table or breadcrumb_table).
        lengths: The length of each chunk for this table, in chunk order.
        average_length: The average of lengths.
        chunk_count: The total number of chunks, used by idf.
        k1: The repeat setting.
        b: The length setting.

    Returns:
        A dictionary from chunk number to total points. Only chunks that
        contain at least one question word are in it.
    """
    totals: Dict[int, float] = {}
    for word in words:
        postings = table.get(word)
        if not postings:
            continue
        word_idf = idf(len(postings), chunk_count)
        for chunk_key, tf in postings.items():
            chunk_number = int(chunk_key)
            points = term_score(
                tf, lengths[chunk_number], average_length, word_idf, k1, b
            )
            totals[chunk_number] = totals.get(chunk_number, 0.0) + points
    return totals


def rank(scores: Dict[int, float]) -> List[tuple]:
    """Sort chunks by score, highest first. Equal scores: lower chunk number first.

    Args:
        scores: A dictionary from chunk number to total points.

    Returns:
        A list of (chunk_number, score) pairs, best first.
    """
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def remove_identical(ranked: List[tuple], records: List[dict], k: int) -> List[int]:
    """Keep the best chunks, dropping exact copies of a span already kept.

    Two chunks are copies only when file path, first character and last
    character are all the same. Overlapping chunks are kept.

    Args:
        ranked: (chunk_number, score) pairs, best first, from rank().
        records: The chunk records of the index, in chunk-number order.
        k: The most chunk numbers to return.

    Returns:
        Up to k chunk numbers, best first.
    """
    kept: List[int] = []
    seen = set()
    for chunk_number, _ in ranked:
        if len(kept) >= k:
            break
        record = records[chunk_number]
        key = (
            record["file_path"],
            record["first_character_index"],
            record["last_character_index"],
        )
        if key in seen:
            continue
        seen.add(key)
        kept.append(chunk_number)
    return kept


def search(
    question: str,
    index: dict,
    k: int,
    k1: float = DEFAULT_K1,
    b: float = DEFAULT_B,
    breadcrumb_weight: float = DEFAULT_BREADCRUMB_WEIGHT,
    question_id: str = "",
) -> List[MinimalSource]:
    """Return up to k sources for one question, best first.

    Args:
        question: The question text.
        index: The dictionary loaded by load_index.
        k: How many sources to return, from 1 to MAX_K.
        k1: The repeat setting. Default 1.5.
        b: The length setting. Default 0.75.
        breadcrumb_weight: How much breadcrumb points count. 0 turns them off.
        question_id: Only used in the no-match log line.

    Returns:
        A list of MinimalSource, with file_path and the two character
        positions. It holds min(k, number of matches) items. It is empty
        when no question word matches, and that case is logged.

    k is not checked here. The pipeline checks it once, before the first
    question, with check_k. The single-query command must do the same.
    """
    words = query_words(question)
    records = index["chunks"]
    chunk_count = len(records)

    scores = score_table(
        words,
        index["corpus_table"],
        index["corpus_lengths"],
        index["average_corpus_length"],
        chunk_count,
        k1,
        b,
    )

    if breadcrumb_weight > 0:
        crumb_scores = score_table(
            words,
            index["breadcrumb_table"],
            index["breadcrumb_lengths"],
            index["average_breadcrumb_length"],
            chunk_count,
            k1,
            b,
        )
        for chunk_number, points in crumb_scores.items():
            scores[chunk_number] = scores.get(chunk_number, 0.0) + breadcrumb_weight * points

    if not scores:
        no_match_logger.warning(
            "no match | question_id=%s | question=%r | words=%s",
            question_id, question, words,
        )
        return []

    kept = remove_identical(rank(scores), records, k)
    return [
        MinimalSource(
            file_path=records[number]["file_path"],
            first_character_index=records[number]["first_character_index"],
            last_character_index=records[number]["last_character_index"],
        )
        for number in kept
    ]
