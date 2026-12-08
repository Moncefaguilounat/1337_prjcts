"""Build the index on the real corpus and print the numbers we need to record.

Run from the RAG project root:
    python3 scripts/measure_index.py

It prints:
- the machine and Python version (so the numbers can be compared later);
- how many files of each type were indexed;
- how many chunks were made, per file type, and how many are empty;
- how long the build took, against the 5-minute limit of the subject;
- the size of index.json, and how long it takes to load it back.
"""

import platform
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.indexer import (  # noqa: E402
    DEFAULT_MAX_CHUNK_SIZE,
    find_source_files,
    index_corpus,
    load_index,
)

CORPUS = "data/raw/vllm-0.10.1"
OUTPUT = "data/processed"
BUILD_LIMIT_SECONDS = 300


def main() -> int:
    corpus = ROOT / CORPUS
    if not corpus.is_dir():
        print(f"Corpus folder not found: {corpus}")
        print("Put the vLLM repository there, then run this again.")
        return 1

    print("=== Machine ===")
    print(f"Platform: {platform.platform()}")
    print(f"Processor: {platform.processor() or 'unknown'}")
    print(f"Python: {platform.python_version()}")
    print(f"Chunk size: {DEFAULT_MAX_CHUNK_SIZE}")

    files = find_source_files(corpus)
    files_by_type = Counter(path.suffix for path in files)
    print("\n=== Files indexed ===")
    print(f"Total: {len(files)}")
    for suffix, count in sorted(files_by_type.items()):
        print(f"  {suffix}: {count}")

    started = time.perf_counter()
    index_path = index_corpus(CORPUS, OUTPUT, str(ROOT), DEFAULT_MAX_CHUNK_SIZE)
    build_seconds = time.perf_counter() - started

    loaded_started = time.perf_counter()
    index = load_index(index_path)
    load_seconds = time.perf_counter() - loaded_started

    records = index["chunks"]
    chunks_by_type = Counter(Path(record["file_path"]).suffix for record in records)
    empty_chunks = sum(1 for length in index["corpus_lengths"] if length == 0)
    longest_chunk = max((r["last_character_index"] - r["first_character_index"] for r in records), default=0)
    size_megabytes = index_path.stat().st_size / 1_000_000

    print("\n=== Chunks ===")
    print(f"Total chunks: {len(records)}")
    for suffix, count in sorted(chunks_by_type.items()):
        print(f"  {suffix}: {count}")
    print(f"Chunks with no words after tokenizing: {empty_chunks}")
    print(f"Longest chunk (characters): {longest_chunk}")
    print(f"Distinct words in the text table: {len(index['corpus_table'])}")
    print(f"Distinct words in the breadcrumb table: {len(index['breadcrumb_table'])}")
    print(f"Average text length (words): {index['average_corpus_length']:.2f}")
    print(f"Average breadcrumb length (words): {index['average_breadcrumb_length']:.2f}")

    print("\n=== Time and size ===")
    print(f"Build time: {build_seconds:.1f} s (limit {BUILD_LIMIT_SECONDS} s)")
    print("Build within the limit: " + ("yes" if build_seconds <= BUILD_LIMIT_SECONDS else "NO"))
    print(f"index.json size: {size_megabytes:.1f} MB")
    print(f"Load time of index.json: {load_seconds:.2f} s")
    print(f"Index written to: {index_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
