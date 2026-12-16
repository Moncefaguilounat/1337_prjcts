"""Tests for the retriever. Each test builds a small index by hand and checks one rule."""

import logging

import pytest

from src.retriever import (
    DEFAULT_K,
    MAX_K,
    check_k,
    idf,
    query_words,
    rank,
    remove_identical,
    search,
    term_score,
)
from src.tokenizer import tokenize


def make_index(chunks):
    """chunks: list of (file_path, text, breadcrumb). Positions are made up per file."""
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
        "chunks": records,
        "corpus_table": corpus_table,
        "breadcrumb_table": crumb_table,
        "corpus_lengths": corpus_lengths,
        "breadcrumb_lengths": crumb_lengths,
        "average_corpus_length": sum(corpus_lengths) / len(corpus_lengths),
        "average_breadcrumb_length": sum(crumb_lengths) / len(crumb_lengths),
    }


ZEBRA_INDEX = make_index([
    ("docs/a.md", "zebra zebra adapter", ""),          # chunk 0
    ("docs/b.md", "zebra run fast now here", ""),      # chunk 1
    ("docs/c.md", "adapter load model", ""),           # chunk 2, no zebra
])


def test_idf_gives_rare_words_more_points():
    assert idf(2, 3) == pytest.approx(0.4700, abs=1e-4)
    assert idf(1, 3) > idf(2, 3) > idf(3, 3) > 0
    print(f"\n    idf(df=2, N=3) = {idf(2, 3):.4f}, idf(df=3, N=3) = {idf(3, 3):.4f}")


def test_each_extra_repeat_adds_fewer_points():
    values = [term_score(tf, 3, 3.0, 1.0, 1.5, 0.0) for tf in range(1, 6)]
    gains = [round(later - earlier, 3) for earlier, later in zip(values, values[1:])]
    print(f"\n    scores for tf 1..5: {[round(v, 3) for v in values]}")
    print(f"    gain from each extra repeat: {gains}")
    assert all(later > earlier for earlier, later in zip(values, values[1:]))
    assert all(later < earlier for earlier, later in zip(gains, gains[1:]))


def test_b_zero_ignores_length_and_b_075_penalises_long_chunks():
    short = term_score(2, 2, 4.0, 1.0, 1.5, 0.0)
    long = term_score(2, 20, 4.0, 1.0, 1.5, 0.0)
    assert short == pytest.approx(long)
    short_b = term_score(2, 2, 4.0, 1.0, 1.5, 0.75)
    long_b = term_score(2, 20, 4.0, 1.0, 1.5, 0.75)
    print(f"\n    b=0: short {short:.3f} = long {long:.3f}; b=0.75: short {short_b:.3f} > long {long_b:.3f}")
    assert short_b > long_b


def test_check_k_accepts_1_to_50_and_rejects_the_rest():
    for good in (1, DEFAULT_K, MAX_K):
        check_k(good)
    for bad in (0, -1, MAX_K + 1, True, "5", 2.5):
        with pytest.raises(ValueError, match="k must be"):
            check_k(bad)
    print(f"\n    default k = {DEFAULT_K}, limit = {MAX_K}; 0, -1, 51, True, '5', 2.5 rejected")


def test_query_words_drop_stopwords_and_repeats():
    words = query_words("How do I load load adapter?")
    print(f"\n    'How do I load load adapter?' -> {words}")
    assert words == ["load", "adapter"]
    assert query_words("how do I") == []
    assert query_words("") == []


def test_zebra_ranks_the_chunk_with_two_repeats_first():
    results = search("zebra", ZEBRA_INDEX, k=5)
    print("\n    results for 'zebra':")
    for source in results:
        print(f"      {source.file_path} {source.first_character_index}..{source.last_character_index}")
    assert [s.file_path for s in results] == ["docs/a.md", "docs/b.md"]


def test_fewer_matches_than_k_returns_only_the_matches():
    results = search("zebra", ZEBRA_INDEX, k=5)
    assert len(results) == 2
    print("\n    k=5, 2 matches -> 2 results returned")


def test_k_one_returns_only_the_best_chunk():
    results = search("zebra", ZEBRA_INDEX, k=1)
    assert [s.file_path for s in results] == ["docs/a.md"]


def test_chunk_without_the_word_is_never_returned():
    results = search("zebra", ZEBRA_INDEX, k=5)
    assert "docs/c.md" not in [s.file_path for s in results]


def test_no_matching_word_gives_empty_list_and_a_log_line(caplog):
    with caplog.at_level(logging.WARNING, logger="retriever.no_match"):
        results = search("unicorn castle", ZEBRA_INDEX, k=5, question_id="q-42")
    print(f"\n    'unicorn castle' -> {results}")
    print(f"    log: {caplog.records[-1].getMessage()}")
    assert results == []
    assert "q-42" in caplog.records[-1].getMessage()


def test_stopword_only_question_is_logged_as_no_match(caplog):
    with caplog.at_level(logging.WARNING, logger="retriever.no_match"):
        assert search("how do I", ZEBRA_INDEX, k=5) == []
    assert caplog.records


def test_equal_scores_put_the_lower_chunk_number_first():
    index = make_index([
        ("docs/a.md", "zebra", ""),
        ("docs/b.md", "zebra", ""),
    ])
    results = search("zebra", index, k=2)
    print(f"\n    two equal chunks -> {[s.file_path for s in results]}")
    assert [s.file_path for s in results] == ["docs/a.md", "docs/b.md"]


def test_identical_spans_are_removed_but_overlapping_spans_are_kept():
    index = make_index([("docs/a.md", "zebra zebra", ""), ("docs/a.md", "zebra", "")])
    index["chunks"][1]["first_character_index"] = 0
    index["chunks"][1]["last_character_index"] = 11
    dup = search("zebra", index, k=5)
    assert len(dup) == 1, "same file, same start, same end must be one result"

    index2 = make_index([("docs/a.md", "zebra zebra", ""), ("docs/a.md", "zebra", "")])
    index2["chunks"][1]["first_character_index"] = 5
    index2["chunks"][1]["last_character_index"] = 20
    overlap = search("zebra", index2, k=5)
    print(f"\n    identical spans -> {len(dup)} result; overlapping spans -> {len(overlap)} results")
    assert len(overlap) == 2


def test_breadcrumb_weight_zero_ignores_breadcrumbs_and_weight_one_uses_them():
    index = make_index([
        ("docs/a.md", "zebra", ""),
        ("docs/b.md", "zebra", "zebra guide"),
    ])
    without = search("zebra", index, k=2, breadcrumb_weight=0.0)
    with_crumbs = search("zebra", index, k=2, breadcrumb_weight=1.0)
    print(f"\n    weight 0: {[s.file_path for s in without]}; weight 1: {[s.file_path for s in with_crumbs]}")
    assert [s.file_path for s in without] == ["docs/a.md", "docs/b.md"]
    assert [s.file_path for s in with_crumbs] == ["docs/b.md", "docs/a.md"]


def test_results_carry_the_exact_path_and_positions_of_the_index():
    results = search("zebra", ZEBRA_INDEX, k=2)
    for source in results:
        record = next(r for r in ZEBRA_INDEX["chunks"] if r["file_path"] == source.file_path)
        assert source.first_character_index == record["first_character_index"]
        assert source.last_character_index == record["last_character_index"]
    assert all(not s.file_path.startswith("/") for s in results)


def test_search_does_not_check_k_and_k_zero_gives_no_results():
    assert search("zebra", ZEBRA_INDEX, k=0) == []
    print("\n    search(k=0) -> [] (k is checked by the pipeline, not by search)")


def test_rank_and_remove_identical_helpers():
    assert rank({0: 1.0, 1: 2.0, 2: 2.0}) == [(1, 2.0), (2, 2.0), (0, 1.0)]
    records = [
        {"file_path": "a", "first_character_index": 0, "last_character_index": 5},
        {"file_path": "a", "first_character_index": 0, "last_character_index": 5},
    ]
    assert remove_identical([(0, 1.0), (1, 0.5)], records, k=5) == [0]
