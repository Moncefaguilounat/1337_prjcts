-One possible benefit: words in the path, like sampler or engine, might help a question that names a module. If that matters, the indexer can add file_path to the searchable text, without changing the breadcrumb. We can test that during the testing phase.

---

-tree-sitter is worth keeping as a later upgrade, if the testing shows that some files do fail.

---

-Test a few sizes once search exists. Try 2000, 1000 and 500. Score each one with Recall@5, which is the pass rule for the moulinette (code ≥ 50%, docs ≥ 80%).

---

-Stage 5 means that every small top-level function is its own section. So a file with many short functions will produce many small chunks. This matches the Markdown rule. Do you want to keep that, or should consecutive small functions be allowed to share a chunk? My recommendation is to keep it for now, then compare both in the testing phase.

---

-logger = logging.getLogger(**name**): creates a logger named after this module. Messages from it go wherever logging is configured. Configuring a log file is the job of the command-line entry point, which we will write later. Until then, the warning goes nowhere.

---

-Null bytes. A file containing a null character can make ast.parse raise ValueError instead of SyntaxError. The vLLM corpus has none, so we leave it out now. If a file ever fails with a ValueError, add it to the except line

---

-Decision record so far

Decision Chosen
Breadcrumb for a method in a chunk alone Class > method
Breadcrumb for several methods in one chunk Class
Breadcrumb for header or trailing lines empty string
Header with one method Class > method (you chose this)
Gap above an item belongs to that item yes
File header and trailing lines separate sections
Nested functions stay with their parent yes
File path in breadcrumb no
Separator >

---

-One observation: fallback chunks are coarser than the AST chunks. The median is 1775 characters, compared with 975 for the AST path, because the fallback cannot see function boundaries. That is the trade-off we accepted for a rare case

---

-our decision is to cut only .py .md .txt files because : Every ground-truth source is one of .py, .md or .txt. The other files never appear as correct answers

---

-right now we are elemenating the overlaping search results out of the top k just if two chunks are exactly matching , same start, same end, same file . we will investigate if matching indexes appear in our results and then act depending on it

---

the moulinette accepts a result list shorter than k?

---

what are the differences between TF-IDF and BM25 , with the explanations of what is TF-IDF
