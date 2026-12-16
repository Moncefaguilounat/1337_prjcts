"""Run retrieval over a whole question file and write the graded JSON file.

This module does no scoring itself. It reads the questions, calls search()
from retriever.py for each one, and writes a StudentSearchResults file.
"""

import json
from pathlib import Path
from typing import Dict, List

from tqdm import tqdm

from .indexer import load_index
from .models import MinimalSearchResults, StudentSearchResults
from .retriever import (
    DEFAULT_B,
    DEFAULT_BREADCRUMB_WEIGHT,
    DEFAULT_K1,
    check_k,
    search,
)

QUESTIONS_KEY = "rag_questions"
REQUIRED_FIELDS = ("question_id", "question")


def read_questions(dataset_path: Path) -> List[Dict[str, str]]:
    """Read a question file and check its shape before any search runs.

    Args:
        dataset_path: The JSON file, with a list under the key "rag_questions".
            Each item needs a text "question_id" and a text "question".
            Other fields, such as the answer, are ignored.

    Returns:
        The list of question items, in file order.

    Raises:
        FileNotFoundError: if the file does not exist.
        ValueError: if the file is not valid JSON, the key is missing, or an
            item is missing a field or has a field that is not text. The
            message names the item position and the field.
    """
    try:
        text = dataset_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FileNotFoundError(f"question file not found: {dataset_path}") from None
    except UnicodeDecodeError as error:
        raise ValueError(f"question file is not UTF-8 text: {dataset_path} ({error})") from error

    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"question file is not valid JSON: {dataset_path} ({error})") from error

    if not isinstance(data, dict) or not isinstance(data.get(QUESTIONS_KEY), list):
        raise ValueError(f"question file must hold a list under '{QUESTIONS_KEY}': {dataset_path}")

    questions = data[QUESTIONS_KEY]
    for position, item in enumerate(questions):
        if not isinstance(item, dict):
            raise ValueError(f"question {position} is not an object")
        for field in REQUIRED_FIELDS:
            if field not in item:
                raise ValueError(f"question {position} is missing '{field}'")
            if not isinstance(item[field], str):
                raise ValueError(f"question {position} has a non-text '{field}'")
    return questions


def answer_question(
    item: Dict[str, str],
    index: dict,
    k: int,
    k1: float,
    b: float,
    breadcrumb_weight: float,
) -> MinimalSearchResults:
    """Run search for one question item and wrap the result in the output model.

    Args:
        item: One question item, with "question_id" and "question".
        index: The loaded index dictionary.
        k: How many sources to return.
        k1: The repeat setting for BM25.
        b: The length setting for BM25.
        breadcrumb_weight: How much breadcrumb points count. 0 turns them off.

    Returns:
        A MinimalSearchResults with the question id, the question text, and
        the retrieved sources. The source list is empty when nothing matches.
    """
    sources = search(
        item["question"],
        index,
        k,
        k1=k1,
        b=b,
        breadcrumb_weight=breadcrumb_weight,
        question_id=item["question_id"],
    )
    return MinimalSearchResults(
        question_id=item["question_id"],
        question=item["question"],
        retrieved_sources=sources,
    )


def search_dataset(
    dataset_path: Path,
    index_path: Path,
    k: int,
    save_directory: Path,
    k1: float = DEFAULT_K1,
    b: float = DEFAULT_B,
    breadcrumb_weight: float = DEFAULT_BREADCRUMB_WEIGHT,
) -> Path:
    """Search every question of a dataset and write the StudentSearchResults file.

    The checks run in this order, so the cheap ones fail first:
    k, then the question file, then the index file. The index is loaded once.

    Args:
        dataset_path: The question file to read.
        index_path: The index file made by the index command.
        k: How many sources to return per question, from 1 to 50.
        save_directory: The folder to write into. It is created if missing.
        k1: The repeat setting for BM25.
        b: The length setting for BM25.
        breadcrumb_weight: How much breadcrumb points count.

    Returns:
        The path of the file written. Its name is the same as the question file.

    Raises:
        ValueError: if k is outside 1..50, or the question file is malformed.
        FileNotFoundError: if the question file or the index file is missing.
    """
    check_k(k)
    questions = read_questions(dataset_path)
    if not index_path.exists():
        raise FileNotFoundError(f"index file not found: {index_path}. Run the index command first.")
    index = load_index(index_path)

    results = [
        answer_question(item, index, k, k1, b, breadcrumb_weight)
        for item in tqdm(questions, desc="searching", unit="question")
    ]
    output = StudentSearchResults(search_results=results, k=k)

    save_directory.mkdir(parents=True, exist_ok=True)
    out_path = save_directory / dataset_path.name
    out_path.write_text(output.model_dump_json(indent=2), encoding="utf-8")
    return out_path
