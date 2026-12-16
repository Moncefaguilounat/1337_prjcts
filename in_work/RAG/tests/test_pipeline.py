"""Tests for the pipeline. Each test writes small files in a temporary folder."""

import json
import logging

import pytest

from src.models import StudentSearchResults
from src.pipeline import read_questions, search_dataset
from src.tokenizer import tokenize


def make_index(chunks):
    """chunks: list of (file_path, text, breadcrumb). Same shape as the real index."""
    records, corpus_table, crumb_table = [], {}, {}
    corpus_lengths, crumb_lengths = [], []
    offsets = {}
    for number, (file_path, text, breadcrumb) in enumerate(chunks):
        start = offsets.get(file_path, 0)
        offsets[file_path] = start + len(text) + 1
        records.append({
            "file_path": file_path,
            "first_character_index": start,
            "last_character_index": start + len(text),
            "text": text,
            "breadcrumb": breadcrumb,
        })
        words = tokenize(text)
        crumbs = tokenize(breadcrumb)
        corpus_lengths.append(len(words))
        crumb_lengths.append(len(crumbs))
        for table, bag in ((corpus_table, words), (crumb_table, crumbs)):
            for word in dict.fromkeys(bag):
                table.setdefault(word, {})[str(number)] = bag.count(word)
    return {
        "max_chunk_size": 2000,
        "chunks": records,
        "corpus_table": corpus_table,
        "breadcrumb_table": crumb_table,
        "corpus_lengths": corpus_lengths,
        "breadcrumb_lengths": crumb_lengths,
        "average_corpus_length": sum(corpus_lengths) / len(corpus_lengths),
        "average_breadcrumb_length": sum(crumb_lengths) / len(crumb_lengths),
    }


@pytest.fixture
def index_file(tmp_path):
    index = make_index([
        ("data/raw/a.md", "zebra zebra adapter", ""),
        ("data/raw/b.md", "zebra run fast now here", ""),
        ("data/raw/c.md", "adapter load model", ""),
    ])
    path = tmp_path / "processed" / "index.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(index), encoding="utf-8")
    return path


def write_dataset(tmp_path, items, name="dataset_docs_public-2.json"):
    path = tmp_path / "datasets" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"rag_questions": items}), encoding="utf-8")
    return path


QUESTIONS = [
    {"question_id": "q1", "question": "zebra", "answer": "ignored", "sources": []},
    {"question_id": "q2", "question": "unicorn castle"},
    {"question_id": "q3", "question": "adapter"},
]


# ---------------------------------------------------------------- reading the question file

def test_read_questions_returns_the_items_in_order(tmp_path):
    path = write_dataset(tmp_path, QUESTIONS)
    items = read_questions(path)
    print(f"\n    read {len(items)} questions: {[i['question_id'] for i in items]}")
    assert [i["question_id"] for i in items] == ["q1", "q2", "q3"]


def test_missing_question_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="question file not found"):
        read_questions(tmp_path / "nope.json")


def test_malformed_json_gives_a_clear_message(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        read_questions(path)
    print("\n    malformed JSON -> ValueError 'not valid JSON'")


def test_missing_rag_questions_key_is_reported(tmp_path):
    path = tmp_path / "wrong.json"
    path.write_text(json.dumps({"items": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="rag_questions"):
        read_questions(path)


def test_item_missing_a_field_names_the_position_and_the_field(tmp_path):
    path = write_dataset(tmp_path, [{"question_id": "q1", "question": "zebra"},
                                    {"question_id": "q2"}])
    with pytest.raises(ValueError, match="question 1 is missing 'question'"):
        read_questions(path)
    print("\n    item 1 without 'question' -> 'question 1 is missing 'question''")


def test_item_with_a_number_as_question_is_rejected(tmp_path):
    path = write_dataset(tmp_path, [{"question_id": "q1", "question": 42}])
    with pytest.raises(ValueError, match="non-text 'question'"):
        read_questions(path)


# ---------------------------------------------------------------- early checks

def test_bad_k_fails_before_the_index_is_read(tmp_path):
    dataset = write_dataset(tmp_path, QUESTIONS)
    missing_index = tmp_path / "does-not-exist.json"
    with pytest.raises(ValueError, match="k must be"):
        search_dataset(dataset, missing_index, 0, tmp_path / "out")
    print("\n    k=0 with a missing index -> the k error comes first (early check)")


def test_missing_index_file_says_to_run_index_first(tmp_path):
    dataset = write_dataset(tmp_path, QUESTIONS)
    with pytest.raises(FileNotFoundError, match="Run the index command first"):
        search_dataset(dataset, tmp_path / "missing.json", 5, tmp_path / "out")


# ---------------------------------------------------------------- the output file

def test_output_has_the_same_file_name_and_is_inside_the_save_folder(tmp_path, index_file):
    dataset = write_dataset(tmp_path, QUESTIONS)
    save = tmp_path / "out" / "UnansweredQuestions"
    out = search_dataset(dataset, index_file, 5, save)
    print(f"\n    input : {dataset.name}\n    output: {out}")
    assert out == save / dataset.name
    assert out.exists()


def test_output_keeps_one_entry_per_question_in_order(tmp_path, index_file):
    dataset = write_dataset(tmp_path, QUESTIONS)
    out = search_dataset(dataset, index_file, 5, tmp_path / "out")
    data = json.loads(out.read_text(encoding="utf-8"))
    ids = [entry["question_id"] for entry in data["search_results"]]
    print(f"\n    question ids in output: {ids}, k in output: {data['k']}")
    assert ids == ["q1", "q2", "q3"]
    assert [entry["question"] for entry in data["search_results"]] == ["zebra", "unicorn castle", "adapter"]
    assert data["k"] == 5


def test_empty_question_gets_an_empty_source_list(tmp_path, index_file):
    dataset = write_dataset(tmp_path, [{"question_id": "e", "question": ""}])
    out = search_dataset(dataset, index_file, 5, tmp_path / "out")
    entry = json.loads(out.read_text(encoding="utf-8"))["search_results"][0]
    print(f"\n    empty question -> retrieved_sources = {entry['retrieved_sources']}")
    assert entry["retrieved_sources"] == []


def test_no_match_question_gets_an_empty_list_and_is_logged(tmp_path, index_file, caplog):
    dataset = write_dataset(tmp_path, [{"question_id": "u", "question": "unicorn castle"}])
    with caplog.at_level(logging.WARNING, logger="retriever.no_match"):
        out = search_dataset(dataset, index_file, 5, tmp_path / "out")
    entry = json.loads(out.read_text(encoding="utf-8"))["search_results"][0]
    assert entry["retrieved_sources"] == []
    assert any("question_id=u" in r.getMessage() for r in caplog.records)


def test_sources_hold_only_the_three_graded_fields_and_exist_in_the_index(tmp_path, index_file):
    dataset = write_dataset(tmp_path, QUESTIONS)
    out = search_dataset(dataset, index_file, 5, tmp_path / "out")
    index = json.loads(index_file.read_text(encoding="utf-8"))
    known = {(r["file_path"], r["first_character_index"], r["last_character_index"])
             for r in index["chunks"]}
    checked = 0
    for entry in json.loads(out.read_text(encoding="utf-8"))["search_results"]:
        for source in entry["retrieved_sources"]:
            assert set(source) == {"file_path", "first_character_index", "last_character_index"}
            assert (source["file_path"], source["first_character_index"], source["last_character_index"]) in known
            checked += 1
    print(f"\n    checked {checked} sources: only 3 fields each, all present in the index")
    assert checked > 0


def test_output_loads_back_as_the_subject_model(tmp_path, index_file):
    dataset = write_dataset(tmp_path, QUESTIONS)
    out = search_dataset(dataset, index_file, 2, tmp_path / "out")
    model = StudentSearchResults.model_validate_json(out.read_text(encoding="utf-8"))
    print(f"\n    loads as StudentSearchResults: {len(model.search_results)} questions, k={model.k}")
    assert model.k == 2
    assert all(len(entry.retrieved_sources) <= 2 for entry in model.search_results)
