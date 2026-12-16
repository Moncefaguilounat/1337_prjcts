"""Command line of the RAG project.

Run from the project root with:
    uv run python -m src <command> [options]

Commands in this file: index, search, search_dataset.
Relative paths are read from the project root, not from the current folder.
Errors are printed as one short line, and the program exits with code 1.
"""

import json
import logging
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import fire

from .indexer import index_corpus, load_index
from .pipeline import search_dataset as run_search_dataset
from .retriever import DEFAULT_K, check_k, search

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = "data/raw"
DEFAULT_OUTPUT = "data/processed"
DEFAULT_INDEX = "data/processed/index.json"
DEFAULT_LOG = "logs/no_match.log"
DEFAULT_CHUNK_SIZE = 2000
NO_MATCH_LOGGER = "retriever.no_match"


def resolve(path_text: str) -> Path:
    """Return an absolute path. A relative path is taken from the project root."""
    path = Path(path_text)
    return path if path.is_absolute() else PROJECT_ROOT / path


def setup_no_match_log(log_path: Path) -> None:
    """Write the no-match lines to the log file.

    No terminal handler is added, so the lines do not appear on the screen.
    Any file handler from an earlier call is removed first, so one run
    never writes to two log files.
    """
    log_path = log_path.resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(NO_MATCH_LOGGER)
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            logger.removeHandler(handler)
            handler.close()
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.WARNING)


@contextmanager
def friendly_errors() -> Iterator[None]:
    """Turn expected errors into one short message on stderr, and exit with 1."""
    try:
        yield
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from None


class Commands:
    """The commands of the project. Each public method is one command."""

    def index(
        self,
        max_chunk_size: int = DEFAULT_CHUNK_SIZE,
        corpus_dir: str = DEFAULT_CORPUS,
        output_dir: str = DEFAULT_OUTPUT,
    ) -> str:
        """Build the index from the raw corpus and save it.

        Args:
            max_chunk_size: The largest chunk in characters, from 1 to 2000.
            corpus_dir: The folder with the raw files, from the project root.
            output_dir: The folder for index.json, from the project root.

        Returns:
            A line with the path of the index file that was written.
        """
        with friendly_errors():
            path = index_corpus(corpus_dir, output_dir, str(PROJECT_ROOT), max_chunk_size)
            return f"Index written to {path}"

    def search(
        self,
        query: str,
        k: int = DEFAULT_K,
        index_path: str = DEFAULT_INDEX,
        log_path: str = DEFAULT_LOG,
    ) -> str:
        """Print the top k sources for one question, as JSON.

        Args:
            query: The question text, in quotes.
            k: How many sources to return, from 1 to 50. Default 10.
            index_path: The index file, from the project root.
            log_path: The file that receives the no-match lines.

        Returns:
            A JSON list. Each item has file_path and the two character positions.
            The list is empty when no word of the query matches.
        """
        with friendly_errors():
            check_k(k)
            setup_no_match_log(resolve(log_path))
            text = str(query)
            if not text.strip():
                print("Empty query: nothing to search for.", file=sys.stderr)
                return "[]"
            index_file = resolve(index_path)
            if not index_file.exists():
                raise FileNotFoundError(
                    f"index file not found: {index_file}. Run the index command first."
                )
            index = load_index(index_file)
            sources = search(text, index, k, question_id="cli")
            return json.dumps([source.model_dump() for source in sources], indent=2)

    def search_dataset(
        self,
        dataset_path: str,
        save_directory: str,
        k: int = DEFAULT_K,
        index_path: str = DEFAULT_INDEX,
        log_path: str = DEFAULT_LOG,
    ) -> str:
        """Search every question of a dataset and write the graded JSON file.

        Args:
            dataset_path: The question file, for example the one under
                data/datasets/UnansweredQuestions/.
            save_directory: The folder for the output. It is created if missing.
            k: How many sources per question, from 1 to 50. Default 10.
            index_path: The index file, from the project root.
            log_path: The file that receives the no-match lines.

        Returns:
            A line with the path of the output file that was written.
        """
        with friendly_errors():
            check_k(k)
            setup_no_match_log(resolve(log_path))
            output = run_search_dataset(
                resolve(dataset_path),
                resolve(index_path),
                k,
                resolve(save_directory),
            )
            return f"Saved student_search_results to {output}"


if __name__ == "__main__":
    fire.Fire(Commands)
