"""Print the text of each missed gold span and of the top-1 retrieved span.

Run from the project root on the laptop, where the corpus lives:
    uv run python show_misses.py <answered.json> <search_results.json>
"""
import json
import sys


def read_span(path, first, last):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return text[first:last + 1]


def main():
    answered_path, search_path = sys.argv[1], sys.argv[2]
    gold = {q["question_id"]: q for q in json.load(open(answered_path))["rag_questions"]}
    results = json.load(open(search_path))["search_results"]

    for r in results:
        g = gold[r["question_id"]]["sources"][0]
        hit = None
        for rank, s in enumerate(r["retrieved_sources"][:5], 1):
            if s["file_path"] != g["file_path"]:
                continue
            a0, a1 = s["first_character_index"], s["last_character_index"]
            b0, b1 = g["first_character_index"], g["last_character_index"]
            inter = max(0, min(a1, b1) - max(a0, b0))
            union = (a1 - a0) + (b1 - b0) - inter
            if union > 0 and inter / union >= 0.05:
                hit = rank
                break
        if hit is not None:
            continue

        print("=" * 70)
        print("Q:", gold[r["question_id"]]["question"])
        print("GOLD %s [%d-%d]" % (g["file_path"], g["first_character_index"], g["last_character_index"]))
        print(repr(read_span(g["file_path"], g["first_character_index"], g["last_character_index"])[:300]))
        top = r["retrieved_sources"][0]
        print("TOP1 %s [%d-%d]" % (top["file_path"], top["first_character_index"], top["last_character_index"]))
        print(repr(read_span(top["file_path"], top["first_character_index"], top["last_character_index"])[:200]))


if __name__ == "__main__":
    main()
