## Chunking strategy

The indexer splits every indexed file into chunks of at most 2000 characters. The default is set by the `--max_chunk_size` option. Each chunk stores its file path, its first and last character positions, its text, and a breadcrumb in its metadata. Positions follow the subject's convention: the first position is included and the last is excluded.

Python files and Markdown files break apart differently, so the project uses two strategies.

### Python files

- The file is parsed with Python's built-in `ast` module. The file is split at its top-level functions and classes.
- Each top-level item takes the blank lines and comments above it. Lines after the last item, such as an `if __name__ == "__main__":` block, join the last item.
- Lines before the first item, such as imports, constants and the license, form a header section with an empty breadcrumb.
- A decorator stays in the same chunk as its function.
- Small items are packed together into one chunk, as long as the total stays within the limit.
- A class that is too big is split into units: its header, then one unit per method. Nested classes are split the same way.
- Breadcrumbs are `Class > method` when a chunk holds one method, `Class` when it holds several methods of the class, and the function name for a function.
- Nested functions stay with their parent.
- A file that cannot be parsed falls back to the plain-text strategy, with empty breadcrumbs. A warning is written to the log.

### Markdown and text files

- A section starts at each heading: a line that begins with 1 to 6 `#` characters followed by a space.
- A heading with no text under it is merged into the next section.
- Fenced code blocks (``` or ~~~) and indented code blocks (four spaces or a tab after a blank line) are kept whole when they fit in the limit. A block that is bigger than the limit is cut only between lines.
- The breadcrumb is the chain of headings open at the section, for example `Installation > Requirements > Linux`.
- `.txt` files use this strategy too.

### Plain-text strategy

The text is split at blank lines, and the paragraphs are packed into chunks up to the limit. This strategy is used only for Python files that cannot be parsed.

### Checks

- No chunk is longer than the limit.
- Before a chunk is kept, its text is compared with the file at its positions.
- Chunks never overlap.
- Every non-blank character of a file belongs to exactly one chunk.
- LF and CRLF line endings give the same chunks.

### Indexed files

The indexer reads only `.py`, `.md` and `.txt` files. The public dataset's correct sources are all of these three types, and the other file types in the repository are not needed to answer those questions.
