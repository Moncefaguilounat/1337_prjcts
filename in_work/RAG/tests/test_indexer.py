"""Tests for the indexer, written so that their output can be read.

Run them and see the report of each test:
    uv run pytest -s -v tests/test_indexer.py

Each test builds a small corpus in a temporary folder, using the REAL chunkers,
prints what it built, and then checks one rule of the indexer.
"""

from collections import Counter
from pathlib import Path

import pytest

from src.indexer import (
    DEFAULT_MAX_CHUNK_SIZE,
    INDEX_FILE_NAME,
    INDEX_FORMAT_VERSION,
    MAX_ALLOWED_CHUNK_SIZE,
    _average,
    build_index,
    find_source_files,
    index_corpus,
    load_index,
    save_index,
)
from src.tokenizer import tokenize

PYTHON_FILE = '''def load_adapter(path):
    """Load the zebra adapter from path."""
    return read(path)


def unload_adapter(path):
    """Remove the adapter."""
    return None
'''

MARKDOWN_FILE = """# Guide

## Install

Run the zebra installer twice. The zebra is fast.
"""

STANDARD_FILES = {
    "code/adapters.py": PYTHON_FILE,
    "docs/guide.md": MARKDOWN_FILE,
    "notes.txt": "Zebra notes.\n",
    "image.png": "this is not text",
    "data.json": "{}",
}


def show(text):
    """Print one line of the report. Visible when pytest runs with -s."""
    print(f"    {text}")


def make_corpus(tmp_path, files):
    """Write the given files under tmp_path/data/raw and return (project root, corpus folder)."""
    root = tmp_path
    corpus = root / "data" / "raw"
    for name, text in files.items():
        path = corpus / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return root, corpus


def build(tmp_path, files, max_chunk_size=DEFAULT_MAX_CHUNK_SIZE):
    """Make a corpus, build its index, and return (project root, corpus folder, index)."""
    root, corpus = make_corpus(tmp_path, files)
    index = build_index(corpus, root, max_chunk_size)
    return root, corpus, index


# ---------------------------------------------------------------- finding files

def test_only_py_md_and_txt_files_are_found(tmp_path):
    root, corpus = make_corpus(tmp_path, STANDARD_FILES)
    found = [path.relative_to(corpus).as_posix() for path in find_source_files(corpus)]
    show(f"files in the corpus: {sorted(STANDARD_FILES)}")
    show(f"files the indexer found: {found}")
    assert found == ["code/adapters.py", "docs/guide.md", "notes.txt"]


def test_hidden_folders_are_not_skipped(tmp_path):
    root, corpus = make_corpus(tmp_path, {".buildkite/check.py": "x = 1\n", "docs/a.md": "Hello.\n"})
    found = [path.relative_to(corpus).as_posix() for path in find_source_files(corpus)]
    show(f"files the indexer found: {found}")
    assert ".buildkite/check.py" in found


# ---------------------------------------------------------------- chunk numbers and paths

def test_chunk_numbers_follow_the_sorted_file_order(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    paths = [record["file_path"] for record in index["chunks"]]
    show("chunk number -> file path:")
    for number, path in enumerate(paths):
        show(f"  chunk {number}: {path}")
    assert paths, "the index has no chunks"
    assert paths == sorted(paths)


def test_paths_are_relative_to_the_project_root_with_forward_slashes(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    stored = sorted({record["file_path"] for record in index["chunks"]})
    show(f"paths stored in the index: {stored}")
    assert stored == ["data/raw/code/adapters.py", "data/raw/docs/guide.md", "data/raw/notes.txt"]
    for path in stored:
        assert not Path(path).is_absolute()
        assert "\\" not in path


def test_positions_point_to_the_exact_text_in_the_file(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    for number, record in enumerate(index["chunks"]):
        file_text = (root / record["file_path"]).read_bytes().decode("utf-8")
        piece = file_text[record["first_character_index"]:record["last_character_index"]]
        assert piece == record["text"], f"chunk {number} does not match its file"
    show(f"checked {len(index['chunks'])} chunks: each text equals its slice of the file")


def test_no_chunk_is_larger_than_the_limit(tmp_path):
    paragraphs = "\n\n".join(" ".join(f"word{n}" for n in range(10)) + f" part{i}" for i in range(30))
    root, corpus, index = build(tmp_path, {"docs/long.md": paragraphs + "\n"}, max_chunk_size=300)
    sizes = [len(record["text"]) for record in index["chunks"]]
    show(f"limit is 300 characters; chunk sizes: {sizes}")
    assert len(sizes) > 1, "the long file should give more than one chunk"
    assert max(sizes) <= 300


# ---------------------------------------------------------------- word tables

def test_corpus_table_lists_exactly_the_chunks_that_contain_each_word(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    table = index["corpus_table"]
    show(f"the word 'zebra' in corpus_table: {table['zebra']}")
    show("meaning: chunk number -> how many times 'zebra' appears in that chunk")
    for word, entries in table.items():
        expected = {}
        for number, record in enumerate(index["chunks"]):
            count = tokenize(record["text"]).count(word)
            if count:
                expected[str(number)] = count
        assert entries == expected, f"wrong entry for {word!r}"
    show(f"checked all {len(table)} words of the corpus table against the chunk texts")


def test_breadcrumb_table_holds_the_breadcrumb_words(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    breadcrumbs = [record["breadcrumb"] for record in index["chunks"]]
    show(f"breadcrumbs stored, in chunk order: {breadcrumbs}")
    table = index["breadcrumb_table"]
    for number, breadcrumb in enumerate(breadcrumbs):
        for word in tokenize(breadcrumb):
            assert str(number) in table[word], f"{word!r} missing for chunk {number}"
    show(f"breadcrumb table words: {sorted(table)}")


# ---------------------------------------------------------------- lengths and averages

def test_lengths_count_the_tokens_of_each_chunk(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    for number, record in enumerate(index["chunks"]):
        assert index["corpus_lengths"][number] == len(tokenize(record["text"]))
        assert index["breadcrumb_lengths"][number] == len(tokenize(record["breadcrumb"]))
    show(f"corpus_lengths: {index['corpus_lengths']}")
    show(f"breadcrumb_lengths: {index['breadcrumb_lengths']}")


def test_average_counts_every_chunk_including_empty_ones(tmp_path):
    files = {"docs/stop.md": "the of to a\n", "docs/real.md": "zebra zebra zebra\n"}
    root, corpus, index = build(tmp_path, files)
    lengths = index["corpus_lengths"]
    show(f"lengths of the chunks: {lengths}")
    show("'the of to a' has only stopwords, so its chunk has length 0 and still counts")
    assert 0 in lengths
    assert index["average_corpus_length"] == pytest.approx(sum(lengths) / len(lengths))
    show(f"average_corpus_length: {index['average_corpus_length']:.2f}")


def test_average_helper_gives_zero_for_an_empty_list():
    assert _average([]) == 0.0
    assert _average([2, 4]) == 3.0
    show("_average([]) = 0.0, _average([2, 4]) = 3.0")


def test_empty_corpus_gives_empty_tables_and_zero_averages(tmp_path):
    root = tmp_path
    corpus = root / "data" / "raw"
    corpus.mkdir(parents=True)
    index = build_index(corpus, root, DEFAULT_MAX_CHUNK_SIZE)
    show(f"empty corpus -> chunks: {index['chunks']}, averages: "
         f"{index['average_corpus_length']}, {index['average_breadcrumb_length']}")
    assert index["chunks"] == []
    assert index["corpus_table"] == {}
    assert index["average_corpus_length"] == 0.0
    assert index["average_breadcrumb_length"] == 0.0


# ---------------------------------------------------------------- determinism and errors

def test_same_corpus_gives_the_same_index_twice(tmp_path):
    root, corpus, first = build(tmp_path, STANDARD_FILES)
    second = build_index(corpus, root, DEFAULT_MAX_CHUNK_SIZE)
    show("building twice gives identical dictionaries")
    assert first == second


@pytest.mark.parametrize("bad_size", [0, -5, MAX_ALLOWED_CHUNK_SIZE + 1])
def test_chunk_size_outside_the_range_is_rejected(tmp_path, bad_size):
    root, corpus = make_corpus(tmp_path, STANDARD_FILES)
    show(f"chunk size {bad_size} -> ValueError expected")
    with pytest.raises(ValueError, match="max_chunk_size"):
        build_index(corpus, root, bad_size)


def test_corpus_outside_the_project_root_is_rejected(tmp_path):
    project = tmp_path / "project"
    outside = tmp_path / "elsewhere"
    project.mkdir()
    outside.mkdir()
    (outside / "a.md").write_text("Hello.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not inside"):
        build_index(outside, project, DEFAULT_MAX_CHUNK_SIZE)
    show("a corpus folder outside the project root is rejected")


def test_file_that_is_not_utf8_stops_the_run(tmp_path):
    root, corpus = make_corpus(tmp_path, {"docs/good.md": "Zebra.\n"})
    (corpus / "docs" / "broken.md").write_bytes(b"\xff\xfe not valid text")
    with pytest.raises(RuntimeError) as info:
        build_index(corpus, root, DEFAULT_MAX_CHUNK_SIZE)
    show(f"error raised: {type(info.value).__name__}, message: {str(info.value)[:80]}")


# ---------------------------------------------------------------- saving and loading

def test_index_records_its_format_version(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    show(f"format_version: {index['format_version']}")
    assert index["format_version"] == INDEX_FORMAT_VERSION == 1


def test_saved_index_loads_back_unchanged_and_is_compact(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    path = save_index(index, tmp_path / "out")
    text = path.read_text(encoding="utf-8")
    show(f"file: {path.name}, size: {len(text.encode('utf-8'))} bytes")
    show(f"first 100 characters: {text[:100]!r}")
    assert path.name == INDEX_FILE_NAME
    assert "\n" not in text, "the JSON should be written on one line"
    assert load_index(path) == index


def test_index_corpus_builds_and_saves_in_one_call(tmp_path):
    root, corpus = make_corpus(tmp_path, STANDARD_FILES)
    path = index_corpus("data/raw", "data/processed", str(root))
    expected = (root / "data" / "processed" / INDEX_FILE_NAME).resolve()
    show(f"index written to: {path}")
    assert path.resolve() == expected
    loaded = load_index(path)
    assert len(loaded["chunks"]) > 0


@pytest.mark.xfail(strict=True, reason="load_index does not check format_version yet")
def test_load_rejects_a_file_with_another_format_version(tmp_path):
    root, corpus, index = build(tmp_path, STANDARD_FILES)
    index["format_version"] = 99
    path = save_index(index, tmp_path / "out")
    show("a file with format_version 99 should be refused by load_index")
    with pytest.raises(ValueError):
        load_index(path)
