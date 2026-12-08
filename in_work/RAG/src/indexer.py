"""Build the search index from the raw corpus.

The index is saved as one JSON file under the output folder. It holds:
- every chunk, numbered 0, 1, 2, ... in sorted file order, with its
  file path, its character positions, its text and its breadcrumb;
- a word table for the chunk text (word -> chunk numbers and counts);
- a word table for the breadcrumbs, kept apart from the text;
- the lengths that BM25 needs at search time.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Dict, List

from .chunking.common import read_text, verify_chunk
from .chunking.markdown_chunker import chunk_markdown
from .chunking.python_chunker import chunk_python
from .models import Chunk
from .tokenizer import tokenize

INDEXED_EXTENSIONS = frozenset({".py", ".md", ".txt"})
MAX_ALLOWED_CHUNK_SIZE = 2000
DEFAULT_MAX_CHUNK_SIZE = 2000
INDEX_FILE_NAME = "index.json"
INDEX_FORMAT_VERSION = 1


def find_source_files(corpus_dir: Path) -> List[Path]:
    """List the files of the corpus that we index, in a fixed order.

    Args:
        corpus_dir: The folder to search. Subfolders are searched too.

    Returns:
        The paths of every file whose extension is in INDEXED_EXTENSIONS,
        sorted by their text form. Other files are ignored.
        The fixed order makes the chunk numbers the same on every run.
    """
    files = [
        path
        for path in corpus_dir.rglob("*")
        if path.is_file() and path.suffix in INDEXED_EXTENSIONS
    ]
    return sorted(files, key=lambda path: path.as_posix())


def chunk_file(relative_path: str, absolute_path: Path, max_chunk_size: int) -> List[Chunk]:
    """Read one file and split it into chunks, using the right strategy.

    Args:
        relative_path: The path to store in each chunk, relative to the project
            root and written with forward slashes.
        absolute_path: The real location of the file on disk.
        max_chunk_size: The largest allowed chunk size in characters.

    Returns:
        The chunks of the file, in file order. Python files (.py) use the Python
        chunker. Markdown and text files (.md, .txt) use the Markdown chunker.
        Every chunk is checked against the file text before it is returned.
        A file that cannot be read raises RuntimeError.
    """
    text = read_text(str(absolute_path))
    if absolute_path.suffix == ".py":
        chunks = chunk_python(relative_path, text, max_chunk_size)
    else:
        chunks = chunk_markdown(relative_path, text, max_chunk_size)
    for chunk in chunks:
        verify_chunk(text, chunk, max_chunk_size)
    return chunks


def build_table(chunks_tokens: List[List[str]]) -> Dict[str, Dict[str, int]]:
    """Build a word table (inverted-index): for each word, 
       the chunks that contain it and how often.

    Args:
        chunks_tokens: One list of tokens per chunk. The position in this list
            is the chunk number.

    Returns:
        A dictionary from each word to a dictionary from the chunk number (as a
        string, because JSON keys are strings) to the count of that word in the
        chunk. A chunk with no tokens adds nothing to the table.
    """
#    table = {
#    "hello": {
#        "1": 2,   # Found 2 times in chunk 1
#        "3": 1    # Found 1 time in chunk 3
#    },
#    "world": {
#        "1": 1,   # Found 1 time in chunk 1
#        "4": 5    # Found 5 times in chunk 4
#    }
#}
    table: Dict[str, Dict[str, int]] = {}
    for chunk_number, tokens in enumerate(chunks_tokens):
        for word, count in Counter(tokens).items():
            table.setdefault(word, {})[str(chunk_number)] = count
    return table


def build_index(corpus_dir: Path, project_root: Path, max_chunk_size: int) -> dict:
    """takes the whole corpus and turns it into a dictionary, ready to be saved.
      It builds the data in memory.

    Returns:
        A dictionary ready to be saved as JSON, with these keys:
        - "format_version": the version of this file layout.
        - "max_chunk_size": the limit used to build the chunks.
        - "chunks": one record per chunk, in chunk-number order. Each record has
          "file_path", "first_character_index", "last_character_index",
          "text" and "breadcrumb". The text is stored only here.
        - "corpus_table" and "breadcrumb_table": the two word tables.
        - "corpus_lengths" and "breadcrumb_lengths": the number of tokens per chunk.
        - "average_corpus_length" and "average_breadcrumb_length": the averages over
          all chunks, 0.0 if there are no chunks.

    Raises:
        ValueError: if max_chunk_size is out of range, or corpus_dir is not inside
            project_root.
    """
    if not 1 <= max_chunk_size <= MAX_ALLOWED_CHUNK_SIZE:
        raise ValueError(
            f"max_chunk_size must be between 1 and {MAX_ALLOWED_CHUNK_SIZE}, got {max_chunk_size}"
        )
    try:
        corpus_dir.relative_to(project_root)
    except ValueError as error:
        raise ValueError(f"corpus folder {corpus_dir} is not inside {project_root}") from error

    records: List[dict] = []
    corpus_tokens: List[List[str]] = []
    breadcrumb_tokens: List[List[str]] = []

    for path in find_source_files(corpus_dir):
        relative_path = path.relative_to(project_root).as_posix()
        for chunk in chunk_file(relative_path, path, max_chunk_size):
            breadcrumb = chunk.metadata.get("breadcrumb", "")
            records.append({
                "file_path": chunk.file_path,
                "first_character_index": chunk.first_character_index,
                "last_character_index": chunk.last_character_index,
                "text": chunk.text,
                "breadcrumb": breadcrumb,
            })
            corpus_tokens.append(tokenize(chunk.text))
            breadcrumb_tokens.append(tokenize(breadcrumb))

    corpus_lengths = [len(tokens) for tokens in corpus_tokens]
    breadcrumb_lengths = [len(tokens) for tokens in breadcrumb_tokens]

    return {
        "format_version": INDEX_FORMAT_VERSION,
        "max_chunk_size": max_chunk_size,
        "chunks": records,
        "corpus_table": build_table(corpus_tokens),
        "breadcrumb_table": build_table(breadcrumb_tokens),
        "corpus_lengths": corpus_lengths,
        "breadcrumb_lengths": breadcrumb_lengths,
        "average_corpus_length": _average(corpus_lengths),
        "average_breadcrumb_length": _average(breadcrumb_lengths),
    }


def _average(numbers: List[int]) -> float:
    """Return the average of a list of numbers, or 0.0 for an empty list.

    Args:
        numbers: The numbers to average, for example the token counts of all chunks.

    Returns:
        The average as a float, or 0.0 when the list is empty.
    """
    if not numbers:
        return 0.0
    return sum(numbers) / len(numbers)


def save_index(index: dict, output_dir: Path) -> Path:
    """Write the index to a JSON file, creating the folder if needed.

    Args:
        index: The dictionary returned by build_index.
        output_dir: The folder to write into, for example data/processed.

    Returns:
        The path of the JSON file that was written.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / INDEX_FILE_NAME
    with path.open("w", encoding="utf-8") as handle:
        json.dump(index, handle, ensure_ascii=False)
    return path


def load_index(path: Path) -> dict:
    """Read an index file written by save_index.

    Args:
        path: The path of the JSON file.

    Returns:
        The index dictionary, as it was saved.
    """
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def index_corpus(corpus_dir: str, output_dir: str, project_root: str,
                 max_chunk_size: int = DEFAULT_MAX_CHUNK_SIZE) -> Path:
    """Build the index for a corpus folder and save it. This is the entry point of the index command.

    Args:
        corpus_dir: The raw corpus folder, for example "data/raw", relative to project_root.
        output_dir: The folder for the saved index, for example "data/processed".
        project_root: The project root folder. Relative folders are read from here.
        max_chunk_size: The largest allowed chunk size in characters.

    Returns:
        The path of the index file that was written.
    """
    root = Path(project_root).resolve()
    corpus = (root / corpus_dir).resolve()
    index = build_index(corpus, root, max_chunk_size)
    return save_index(index, (root / output_dir).resolve())
