"""split Markdown and plain text files to Chunks"""

from ..models import Chunk
from .common import (
    build_line_starts,
    lines_to_span,
    pack_units,
)

FENCE_CHARS = ("`", "~")
MIN_FENCE_LENGTH = 3
MAX_HEADING_LEVEL = 6
INDENT_PREFIXES = ("    ", "\t")
BREADCRUMB_SEPARATOR = " > "


def get_lines(text: str, starts: list[int]) -> list[str]:
    """ this cuts the file text into lines and put them in 
        a list of strings where item 0 is line 0 and item 1 is line 1
        and so on"""
    lines: list[str] = []
    for line_number in range(len(starts)):
        start, end = lines_to_span(starts, len(text), line_number, line_number)
        lines.append(text[start:end])
    return lines


def fence_info(line: str) -> tuple[str, int] | None:
    """If the line opens or closes a fence, return its character and its length."""
    stripped = line.lstrip()
    if not stripped or stripped[0] not in FENCE_CHARS:
        return None
    char = stripped[0]
    run = len(stripped) - len(stripped.lstrip(char))
    if run < MIN_FENCE_LENGTH:
        return None
    return char, run


def find_fence_flags(lines: list[str]) -> list[bool]:
    """Mark every line that is part of a fenced code block, fences included."""
    flags: list[bool] = []
    open_fence: tuple[str, int] | None = None
    for line in lines:
        info = fence_info(line)
        if open_fence is None:
            if info is not None:
                open_fence = info
                flags.append(True)
            else:
                flags.append(False)
            continue

        flags.append(True)
        char, run = open_fence
        is_closing = (
            info is not None
            and info[0] == char
            and info[1] >= run
            and line.strip() == char * info[1]
        )
        if is_closing:
            open_fence = None
    return flags


def find_indented_flags(lines: list[str], fence_flags: list[bool]) -> list[bool]:
    """Mark indented code blocks: an indented line that follows a blank line.

    Blank lines inside such a block are marked too, but only when the block
    goes on after them. Trailing blank lines stay unmarked.
    """
    flags = [False] * len(lines)
    in_block = False
    pending_blanks: list[int] = []
    previous_blank = True

    for line_number, line in enumerate(lines):
        if fence_flags[line_number]:
            in_block = False
            pending_blanks = []
            previous_blank = False
            continue

        if line.strip() == "":
            if in_block:
                pending_blanks.append(line_number)
            previous_blank = True
            continue

        is_indented = line.startswith(INDENT_PREFIXES)
        if in_block and is_indented:
            flags[line_number] = True
            for blank in pending_blanks:
                flags[blank] = True
            pending_blanks = []
        elif is_indented and previous_blank:
            in_block = True
            flags[line_number] = True
            pending_blanks = []
        else:
            in_block = False
            pending_blanks = []
        previous_blank = False

    return flags


def find_flags(lines: list[str]) -> list[bool]:
    """True for every line that must never be cut: fenced or indented code."""
    fence_flags = find_fence_flags(lines)
    indented_flags = find_indented_flags(lines, fence_flags)
    return [fenced or indented for fenced, indented in zip(fence_flags, indented_flags)]


def find_headings(lines: list[str],
                  flags: list[bool]) -> list[tuple[int, int, str]]:
    """headings tell us where a topic starts.
        We cut sections at headings, 
        and we build the breadcrumb from them"""
    """ the breadcrumb s the ttle that tells 
    the reader and the search what the piece s about"""

    headings: list[tuple[int, int, str]] = []
    for line_number, line in enumerate(lines):
        if flags[line_number]:
            continue
        content = line.rstrip("\r\n")
        level = len(content) - len(content.lstrip("#"))
        has_space = content[level:level + 1] == " "
        if 1 <= level <= MAX_HEADING_LEVEL and has_space:
            title = content[level:].strip()
            headings.append((line_number, level, title))
    return headings


def build_sections(
    line_count: int,
    headings: list[tuple[int, int, str]],
    is_blank: list[bool],
) -> list[tuple[int, int]]:
    """Split the file into sections, one per heading.

    Arguments:
        line_count: number of lines in the file.
        headings: one (line_index, level, title) tuple per heading, 0-based line index.
        is_blank: one bool per line. True means the line has only spaces or nothing.

    Returns:
        A list of (first_line, last_line) pairs, 0-based and inclusive.
        A heading with no text under it (only blank lines up to the next heading)
        is merged into the next section.
        Text before the first heading becomes its own section.
    """
    if line_count == 0:
        return []

    heading_lines = {line for line, _, _ in headings}
    starts = [line for line, _, _ in headings]
    if not starts or starts[0] != 0:
        starts.insert(0, 0)

    sections: list[tuple[int, int]] = []
    pending_start: int | None = None

    for index, start in enumerate(starts):
        if index + 1 < len(starts):
            end = starts[index + 1] - 1
        else:
            end = line_count - 1

        # Is this section only a heading plus blank lines?
        has_text = any(not is_blank[line] for line in range(start + 1, end + 1))
        heading_only = start in heading_lines and not has_text

        if heading_only:
            if pending_start is None:
                pending_start = start
            continue

        if pending_start is not None:
            start = pending_start
            pending_start = None
        sections.append((start, end))

    if pending_start is not None:
        sections.append((pending_start, line_count - 1))

    return sections


def heading_path(headings: list[tuple[int, int, str]], line: int) -> list[str]:

    """Return the chain of headings that are open at this line, outermost first."""
    stack: list[tuple[int, str]] = []
    for line_number, level, title in headings:
        if line_number > line:
            break
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
    return [title for _, title in stack]


def section_breadcrumb(headings: list[tuple[int, int, str]],
                       first: int, last: int) -> str:
    """Build the breadcrumb for a section from the last heading inside it."""
    inside = [line for line, _, _ in headings if first <= line <= last]
    if inside:
        path = heading_path(headings, inside[-1])
    else:
        path = heading_path(headings, first)
    return BREADCRUMB_SEPARATOR.join(path)


def group_units(flags: list[bool], first: int, last: int) -> list[tuple[int, int]]:
    """Group lines into units: a code block is one unit, every other line is one unit."""
    units: list[tuple[int, int]] = []
    line = first
    while line <= last:
        if flags[line]:
            block_end = line
            while block_end + 1 <= last and flags[block_end + 1]:
                block_end += 1
            units.append((line, block_end))
            line = block_end + 1
        else:
            units.append((line, line))
            line += 1
    return units


def split_large_fence(
    lines: list[str],
    starts: list[int],
    text: str,
    first: int,
    last: int,
    max_size: int,
) -> list[tuple[int, int]]:
    """Cut a fenced block at its blank lines, only when the whole block is too big.

    Arguments:
        lines: every line of the file, as returned by get_lines.
        starts: the start character of every line, from build_line_starts.
        text: the whole file text.
        first: 0-based index of the opening fence line.
        last: 0-based index of the closing fence line.
        max_size: the largest allowed chunk size in characters.

    Returns:
        A list of (first_line, last_line) pairs, 0-based and inclusive.
        A block that fits is returned as one pair. A bigger block is cut
        after each blank line, so each pair is one paragraph of the block.
        The blank line stays with the paragraph above it.
    """
    block_start, block_end = lines_to_span(starts, len(text), first, last)
    if block_end - block_start <= max_size:
        return [(first, last)]

    pieces: list[tuple[int, int]] = []
    piece_first = first
    for line_number in range(first, last):
        if lines[line_number].strip() == "":
            pieces.append((piece_first, line_number))
            piece_first = line_number + 1
    pieces.append((piece_first, last))
    return pieces


def chunk_markdown(file_path: str, text: str, max_size: int) -> list[Chunk]:
    """Turn the text of one Markdown or plain-text file into chunks."""
    starts = build_line_starts(text)
    if not starts:
        return []

    lines = get_lines(text, starts)
    flags = find_flags(lines)
    fence_flags = find_fence_flags(lines)
    headings = find_headings(lines, flags)
    is_blank = [not line.strip() for line in lines]

    chunks: list[Chunk] = []
    for first, last in build_sections(len(lines), headings, is_blank):
        breadcrumb = section_breadcrumb(headings, first, last)
        units: list[tuple[int, int, None]] = []
        for unit_first, unit_last in group_units(flags, first, last):
            if fence_flags[unit_first]:
                pieces = split_large_fence(
                    lines, starts, text, unit_first, unit_last, max_size
                )
            else:
                pieces = [(unit_first, unit_last)]
            for piece_first, piece_last in pieces:
                units.append((piece_first, piece_last, None))
        for span_start, span_end, _ in pack_units(starts, len(text), units, max_size):
            piece = text[span_start:span_end]
            if piece.strip() == "":
                continue
            chunks.append(
                Chunk(
                    file_path=file_path,
                    text=piece,
                    first_character_index=span_start,
                    last_character_index=span_end,
                    metadata={"breadcrumb": breadcrumb},
                )
            )
    return chunks
