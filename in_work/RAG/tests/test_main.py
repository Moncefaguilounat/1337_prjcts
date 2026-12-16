"""Tests for the command line. They call the commands directly, with files in a temporary folder."""

import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest

from src import __main__ as cli
from src.__main__ import Commands
from src.tokenizer import tokenize


def make_index(chunks):
    records, corpus_table, crumb_table = [], {}, {}
    corpus_lengths, crumb_lengths = [], []
    offsets = {}
    for number, (file_path, text, breadcrumb) in enumerate(chunks):
        start = offsets.get(file_path, 0)
        offsets[file_path] = start + len(text) + 1
        records.append({"file_path": file_path, "first_character_index": start,
                        "last_character_index": start + len(text),
                        "text": text, "breadcrumb": breadcrumb})
        words, crumbs = tokenize(text), tokenize(breadcrumb)
        corpus_lengths.append(len(words))
        crumb_lengths.append(len(crumbs))
        for table, bag in ((corpus_table, words), (crumb_table, crumbs)):
            for word in dict.fromkeys(bag):
                table.setdefault(word, {})[str(number)] = bag.count(word)
    return {"chunks": records, "corpus_table": corpus_table,
            "breadcrumb_table": crumb_table, "corpus_lengths": corpus_lengths,
            "breadcrumb_lengths": crumb_lengths,
            "average_corpus_length": sum(corpus_lengths) / len(corpus_lengths),
            "average_breadcrumb_length": sum(crumb_lengths) / len(crumb_lengths)}


@pytest.fixture
def paths(tmp_path):
    index_file = tmp_path / "processed" / "index.json"
    index_file.parent.mkdir(parents=True)
    index_file.write_text(json.dumps(make_index([
        ("data/raw/a.md", "zebra zebra adapter", ""),
        ("data/raw/b.md", "zebra run fast now here", ""),
        ("data/raw/c.md", "adapter load model", ""),
    ])), encoding="utf-8")
    question_file = tmp_path / "datasets" / "dataset_docs_public-2.json"
    question_file.parent.mkdir(parents=True)
    question_file.write_text(json.dumps({"rag_questions": [
        {"question_id": "q1", "question": "zebra"},
        {"question_id": "q2", "question": "unicorn castle"},
    ]}), encoding="utf-8")
    return {
        "index": str(index_file),
        "log": str(tmp_path / "logs" / "no_match.log"),
        "questions": str(question_file),
        "save": str(tmp_path / "out" / "UnansweredQuestions"),
    }


def test_default_k_is_ten_for_search_and_search_dataset():
    assert inspect.signature(Commands.search).parameters["k"].default == 10
    assert inspect.signature(Commands.search_dataset).parameters["k"].default == 10
    print("\n    default k = 10 for search and search_dataset")


def test_search_prints_sources_as_json_with_only_three_fields(paths, capsys):
    out = Commands().search("zebra", k=5, index_path=paths["index"], log_path=paths["log"])
    sources = json.loads(out)
    print(f"\n    search 'zebra' -> {[s['file_path'] for s in sources]}")
    assert [s["file_path"] for s in sources] == ["data/raw/a.md", "data/raw/b.md"]
    assert all(set(s) == {"file_path", "first_character_index", "last_character_index"} for s in sources)


def test_search_with_k_zero_or_51_exits_with_a_short_message(paths, capsys):
    for bad in (0, 51):
        with pytest.raises(SystemExit) as info:
            Commands().search("zebra", k=bad, index_path=paths["index"], log_path=paths["log"])
        assert info.value.code == 1
    err = capsys.readouterr().err
    print(f"\n    stderr: {err.strip().splitlines()[0]}")
    assert "k must be a whole number from 1 to 50" in err
    assert "Traceback" not in err


def test_search_with_a_missing_index_says_to_run_index_first(paths, tmp_path, capsys):
    with pytest.raises(SystemExit):
        Commands().search("zebra", index_path=str(tmp_path / "nope.json"), log_path=paths["log"])
    err = capsys.readouterr().err
    print(f"\n    stderr: {err.strip()}")
    assert "Run the index command first" in err


def test_empty_query_prints_an_empty_list_and_a_message(paths, capsys):
    out = Commands().search("   ", index_path=paths["index"], log_path=paths["log"])
    captured = capsys.readouterr()
    print(f"\n    empty query -> {out!r}; message: {captured.err.strip()}")
    assert out == "[]"
    assert "Empty query" in captured.err


def test_no_match_is_written_to_the_log_file_not_the_terminal(paths, capsys):
    out = Commands().search("unicorn castle", index_path=paths["index"], log_path=paths["log"])
    captured = capsys.readouterr()
    log_text = Path(paths["log"]).read_text(encoding="utf-8")
    print(f"\n    log file says: {log_text.strip()}")
    assert json.loads(out) == []
    assert "unicorn castle" in log_text
    assert "unicorn" not in captured.out + captured.err


def test_search_dataset_writes_the_output_with_the_input_name(paths):
    message = Commands().search_dataset(
        paths["questions"], paths["save"], k=3,
        index_path=paths["index"], log_path=paths["log"])
    out = Path(paths["save"]) / "dataset_docs_public-2.json"
    print(f"\n    {message}")
    assert message.endswith(str(out))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [entry["question_id"] for entry in data["search_results"]] == ["q1", "q2"]
    assert data["k"] == 3


def test_search_dataset_with_a_missing_question_file_gives_a_short_message(paths, capsys):
    with pytest.raises(SystemExit):
        Commands().search_dataset("nope.json", paths["save"],
                                  index_path=paths["index"], log_path=paths["log"])
    err = capsys.readouterr().err
    print(f"\n    stderr: {err.strip()}")
    assert "question file not found" in err


def test_index_command_passes_the_chunk_size_and_reports_the_path(monkeypatch, tmp_path):
    seen = {}

    def fake_index_corpus(corpus_dir, output_dir, project_root, max_chunk_size):
        seen.update(corpus_dir=corpus_dir, output_dir=output_dir, size=max_chunk_size)
        return tmp_path / "index.json"

    monkeypatch.setattr(cli, "index_corpus", fake_index_corpus)
    message = Commands().index(max_chunk_size=1000)
    print(f"\n    index passed {seen}; message: {message}")
    assert seen == {"corpus_dir": "data/raw", "output_dir": "data/processed", "size": 1000}
    assert str(tmp_path / "index.json") in message


def test_index_with_a_bad_chunk_size_gives_a_short_message(capsys):
    with pytest.raises(SystemExit):
        Commands().index(max_chunk_size=5000)
    assert "max_chunk_size must be between" in capsys.readouterr().err


def test_module_runs_from_the_command_line_and_shows_help():
    result = subprocess.run(
        [sys.executable, "-m", "src", "search", "--help"],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True, text=True, timeout=60,
    )
    shown = result.stdout + result.stderr
    print(f"\n    'python -m src search --help' exit code: {result.returncode}")
    assert result.returncode == 0
    assert "--k" in shown
