"""Shared helpers for every chunker: reading files, line maps, spans and checks.

Conventions used throughout this module:
- A position is a character index into the file text (0 is the first character).
- A span is a pair (start, end). The start is included and the end is excluded,
  so text[start:end] is the span's text.
- A line number is 0-based. Line n starts at starts[n].
"""

from ..models import Chunk


def read_text(file_path: str) -> str:
    """Read a file as UTF-8 text, keeping its line endings unchanged.

    Raises RuntimeError if the file cannot be opened or is not valid UTF-8.
    """
    try:
        with open(file_path, "r", encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise RuntimeError(
            f"Could not open the source file '{file_path}': {error}"
        ) from error


def build_line_starts(source: str) -> list[int]:
    """Return the character position where each line begins.

    A line ends at "\\n" or at "\\r\\n". A lone "\\r" is not treated as a line
    break. A trailing line break does not start an extra empty line.
    An empty source gives an empty list.
    """
    if not source:
        return []

    starts = [0]
    i = 0
    n = len(source)

    while i < n:
        ch = source[i]

        if ch == "\r":
            if i + 1 < n and source[i + 1] == "\n":
                i += 2
            else:
                i += 1
                continue
        elif ch == "\n":
            i += 1
        else:
            i += 1
            continue
        # A line break was just consumed, so the next line starts here.
        if i < n:
            starts.append(i)

    return starts


def lines_to_span(starts: list[int], text_length: int, start_line: int,
                  end_line: int) -> tuple[int, int]:
    """Return the span that covers the lines from start_line to end_line.

    The span includes the line break at the end of end_line. For the last line
    of the file, the span ends at text_length.
    Raises ValueError if the line numbers are out of range.
    """
    if start_line < 0 or end_line < start_line or end_line >= len(starts):
        raise ValueError(
            f"numbers entered as arguments are not valid {start_line}, {end_line}"
        )
    end = starts[end_line + 1] if end_line + 1 < len(starts) else text_length
    return (starts[start_line], end)


def split_span_by_lines(starts: list[int], text_length: int, first_line: int,
                        last_line: int, max_size: int) -> list[tuple[int, int]]:
    """Cut the lines from first_line to last_line into spans of at most max_size.

    Whole lines are packed together while they fit. A line that is too long
    on its own is cut into character pieces by split_chars.
    Raises ValueError if max_size is not positive or the line numbers are invalid.
    """
    if max_size <= 0 or first_line < 0 or last_line < first_line or last_line >= len(starts):
        raise ValueError(
            "numbers entered as arguments are not valid "
            f"{first_line}, {last_line}, {max_size}"
        )
    window_start = first_line
    line = first_line
    windows: list[tuple[int, int]] = []

    while line <= last_line:
        start, end = lines_to_span(starts, text_length, window_start, line)
        if end - start <= max_size:
            line += 1
            continue

        if line > window_start:
            windows.append(lines_to_span(starts, text_length, window_start, line - 1))
            window_start = line

        else:
            windows.extend(split_chars(starts, text_length, line, max_size))
            window_start = line + 1
            line += 1

    if window_start <= last_line:
        windows.append(lines_to_span(starts, text_length, window_start, last_line))

    return windows


def split_chars(starts: list[int], text_length: int, line: int,
                max_size: int) -> list[tuple[int, int]]:
    """Cut one line into pieces of at most max_size characters.

    Used only for a single line that is too long to fit in any window.
    Raises ValueError if max_size is not positive.
    """
    if max_size <= 0:
        raise ValueError(f"max_size must be positive, got {max_size}")
    start, end = lines_to_span(starts, text_length, line, line)
    pieces: list[tuple[int, int]] = []
    pos = start
    while pos < end:
        piece_end = min(pos + max_size, end)
        pieces.append((pos, piece_end))
        pos = piece_end
    return pieces


def verify_chunk(file_text: str, chunk: Chunk, max_size: int) -> None:
    """Check that a chunk's text is exactly the file's text at its address.

    Raises ValueError if the address is out of range or empty, if the chunk
    is longer than max_size, or if its text does not match the file.
    """
    start = chunk.first_character_index
    end = chunk.last_character_index

    if start < 0 or end > len(file_text) or start >= end:
        raise ValueError(
            f"chunk address is out of range or empty: {start}..{end} "
            f"(file length {len(file_text)})"
        )
    if end - start > max_size:
        raise ValueError(
            f"chunk is too long: {end - start} characters, limit is {max_size}"
        )
    if file_text[start:end] != chunk.text:
        raise ValueError(f"chunk text does not match the file at {start}..{end}")

def pack_units(
    starts: list[int],
    text_length: int,
    units: list[tuple[int, int, str | None]],
    max_size: int,
) -> list[tuple[int, int, list[str | None]]]:
    """Fill windows with whole units, up to max_size characters each.

    Args:
        starts: The line map of the file.
        text_length: The total number of characters in the file.
        units: The units to pack, in file order. Each is
            (first_line, last_line, label), with lines counted from 0 and
            last_line inclusive. The label is any value the caller wants back
            for the window, such as a method name, or None.
        max_size: The maximum size of a window in characters.

    Returns:
        A list of (start, end, labels) tuples, in order.
        - start and end are character positions. The end is excluded.
        - labels is the list of the labels of the units in the window, in order.
        A unit that is bigger than max_size on its own is cut by
        split_span_by_lines. Each piece becomes its own window that carries
        the unit's label.
    """
    windows: list[tuple[int, int, list[str | None]]] = []
    open_first: int | None = None
    open_last = 0
    open_labels: list[str | None] = []

    for unit_first, unit_last, label in units:
        unit_start, unit_end = lines_to_span(starts, text_length, unit_first, unit_last)

        if unit_end - unit_start > max_size:
            if open_first is not None:
                start, end = lines_to_span(starts, text_length, open_first, open_last)
                windows.append((start, end, open_labels))
                open_first = None
                open_labels = []
            for piece_start, piece_end in split_span_by_lines(
                starts, text_length, unit_first, unit_last, max_size
            ):
                windows.append((piece_start, piece_end, [label]))
            continue

        if open_first is None:
            open_first, open_last, open_labels = unit_first, unit_last, [label]
            continue

        wide_start, wide_end = lines_to_span(starts, text_length, open_first, unit_last)
        if wide_end - wide_start <= max_size:
            open_last = unit_last
            open_labels.append(label)
        else:
            start, end = lines_to_span(starts, text_length, open_first, open_last)
            windows.append((start, end, open_labels))
            open_first, open_last, open_labels = unit_first, unit_last, [label]

    if open_first is not None:
        start, end = lines_to_span(starts, text_length, open_first, open_last)
        windows.append((start, end, open_labels))
    return windows