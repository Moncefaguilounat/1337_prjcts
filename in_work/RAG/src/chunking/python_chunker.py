"""this file is responsible for chunking the python files , for more informations
about the ideas interpreted in this file reffer to the readme file"""


from ..models import Chunk
from .common import (
    build_line_starts,
    lines_to_span,
    pack_units,
)

import ast
import logging

logger = logging.getLogger(__name__)
DEFINITION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
BREADCRUMB_SEPARATOR = " > "


def python_breadcrumb(item_name: str | None, method_names: list[str]) -> str:
    """Build the breadcrumb label for one chunk.

    Args:
        item_name: The name of the top-level function or class that the chunk
            belongs to. None for a file header or trailing lines.
        method_names: The names of the methods whose code is in this chunk,
            in file order. Empty for a whole function, a whole class, a class
            header, or a gap.

    Returns:
        - "" when item_name is None (file header or trailing lines).
        - "Class > method" when the chunk holds exactly one method.
        - "Class" when the chunk holds several methods of the class.
        - The item name alone when method_names is empty, for example
          "helper" for a top-level function or "Engine" for a whole class.

    The rule for methods lives here, so the caller only passes the names.
    """
    if item_name is None:
        return ""
    if len(method_names) == 1:
        return BREADCRUMB_SEPARATOR.join([item_name, method_names[0]])
    return item_name


def parse_python(file_path: str, text: str) -> ast.Module | None:
    """Parse the text of a Python file into a syntax tree.

    Args:
        file_path: Path of the file. It is used only in the warning message
            and in the parser's error messages, never to read the file.
        text: The full text of the file, exactly as read from disk.

    Returns:
        An ast.Module, the root of the syntax tree, if the file parses.
        None if the file has a syntax error. In that case a warning is
        written to the log, and the caller must use the line-based chunker.

    The tree gives the line number of every top-level item (imports,
    functions, classes). The rest of the Python chunker uses those numbers.
    """
    try:
        return ast.parse(text, filename=file_path)
    except SyntaxError as error:
        logger.warning(
            "Could not parse %s (line %s): %s. Using line-based chunking.",
            file_path,
            error.lineno,
            error.msg,
        )
        return None


def top_level_items(tree: ast.Module) -> list[tuple[int, int, ast.AST]]:
    """Return the top-level functions and classes of a file, in file order.

    Args:
        tree: The syntax tree of the file, as returned by parse_python.

    Returns:
        One tuple per item: (first_line, last_line, node).
        - first_line is the first line of the item, counted from 0. For a
          decorated item it is the line of the first decorator, so the
          decorators stay with the function.
        - last_line is the last line of the item, counted from 0, inclusive.
        - node is the tree node, kept so later steps can read the name and
          the methods of a class.
        Only def, async def and class statements at the top level of the
        file are returned. Imports, assignments and definitions nested in
        an "if" or "try" block are not returned; they belong to the gaps.

    Line numbers in the tree start at 1. They are converted to start at 0,
    the same convention as the rest of the chunker.
    """
    items: list[tuple[int, int, ast.AST]] = []
    for node in tree.body:
        if not isinstance(node, DEFINITION_TYPES):
            continue
        first_line = _first_line(node)
        assert node.end_lineno is not None
        items.append((first_line, node.end_lineno - 1, node))
    return items


def python_sections(
    items: list[tuple[int, int, ast.AST]], line_count: int
) -> list[tuple[int, int, ast.AST | None]]:
    """works on the whole file. It answers:
      "Where are the big boundaries?" Its output is one section 
      per top-level function or class, plus the header 
      and the trailing lines.

    Args:
        items: The top-level items from top_level_items. Each is
            (first_line, last_line, node), counted from 0, inclusive.
            They must be in file order and must not overlap.
        line_count: The total number of lines in the file.

    Returns:
        A list of (first_line, last_line, node) tuples, in file order.
        - A section with a node is one top-level function or class. It
          starts at the first line after the previous item, so it also
          includes the lines above it (blank lines, comments, decorators).
        - A section with node None is a gap that has no item: the file
          header before the first item (imports, module docstring), or the
          trailing lines after the last item.
        Together the sections cover every line exactly once.
    """
    sections: list[tuple[int, int, ast.AST | None]] = []
    if line_count == 0:
        return sections
    if not items:
        return [(0, line_count - 1, None)]

    first_item_line = items[0][0]
    if first_item_line > 0:
        sections.append((0, first_item_line - 1, None))

    section_start = first_item_line
    for _, last, node in items:
        sections.append((section_start, last, node))
        section_start = last + 1

    if section_start < line_count:
        last_first, _, last_node = sections[-1]
        sections[-1] = (last_first, line_count - 1, last_node)
    return sections


def _first_line(node: ast.stmt) -> int:
    """Return the 0-based first line of a definition, counting its decorators.

    Args:
        node: A statement from the syntax tree.

    Returns:
        The line of the first decorator if there is one, otherwise the line of
        the def or class keyword. Counted from 0.
    """
    first = node.lineno
    decorators = node.decorator_list if isinstance(node, DEFINITION_TYPES) else []
    for decorator in decorators:
        first = min(first, decorator.lineno)
    return first - 1


def _last_line(node: ast.stmt) -> int:
    """Return the 0-based last line of a statement, inclusive.

    Args:
        node: A statement from the syntax tree.

    Returns:
        The last line of the statement, counted from 0.
    """
    assert node.end_lineno is not None
    return node.end_lineno - 1


def _span_size(starts: list[int], text_length: int, first: int, last: int) -> int:
    """Return how many characters the lines first to last take, line breaks included.

    Args:
        starts: The line map of the file.
        text_length: The total number of characters in the file.
        first: The first line, counted from 0.
        last: The last line, counted from 0, inclusive.

    Returns:
        The number of characters from the start of line first to the end of
        line last.
    """
    start, end = lines_to_span(starts, text_length, first, last)
    return end - start


def _class_units(
    class_node: ast.ClassDef,
    first: int,
    last: int,
    own_label: str | None,
    starts: list[int],
    text_length: int,
    max_size: int,
) -> list[tuple[int, int, str | None]]:
    """Split one class into units: its header, then one unit per method.

    Args:
        class_node: The class to split.
        first: The first line of the class's span, including any lines above it.
        last: The last line of the class's span, inclusive.
        own_label: None for a top-level class. For a nested class, its name
            with any outer names before it, for example "Inner".
        starts: The line map of the file.
        text_length: The total number of characters in the file.
        max_size: The maximum size of a chunk in characters. A nested class
            is split only if it is bigger than this.

    Returns:
        A list of (first_line, last_line, label) tuples in file order.
        - The header covers the lines from first up to the line before the
          first member. Its label is own_label.
        - Each member (method or nested class) gets one unit. Its label is
          the member's name, with the prefix of the enclosing class added
          when there is one, for example "Inner > method".
        - Lines between two members go with the member below them. Lines
          after the last member go with the last member.
        A class with no members is returned as one unit.
    """
    members = [n for n in class_node.body if isinstance(n, DEFINITION_TYPES)]
    if not members:
        return [(first, last, own_label)]

    child_prefix = (
    ""
    if own_label is None
    else own_label + BREADCRUMB_SEPARATOR
    )
    header_end = _first_line(members[0]) - 1
    units: list[tuple[int, int, str | None]] = [(first, header_end, own_label)]

    start = header_end + 1
    for index, member in enumerate(members):
        is_last = index == len(members) - 1
        end = last if is_last else _last_line(member)
        label = child_prefix + member.name
        if (
            isinstance(member, ast.ClassDef)
            and _span_size(starts, text_length, start, end) > max_size
        ):
            units.extend(
                _class_units(member, start, end, label, starts, text_length, max_size)
            )
        else:
            units.append((start, end, label))
        start = end + 1
    return units


def section_units(
    starts: list[int],
    text_length: int,
    first: int,
    last: int,
    node: ast.AST | None,
    max_size: int,
) -> list[tuple[int, int, str | None]]:
    """works inside one section. It answers: 
    "What are the smallest pieces that must stay together
    inside this section?" Its output is the units, 
    which are the pieces the packer will join into windows.

    Args:
        starts: The line map of the file.
        text_length: The total number of characters in the file.
        first: The first line of the section, counted from 0.
        last: The last line of the section, counted from 0, inclusive.
        node: The top-level item of the section, or None for a gap.
        max_size: The maximum size of a chunk in characters.

    Returns:
        A list of (first_line, last_line, label) tuples covering the section
        exactly once, in file order. The label is None for a whole unit, and
        the method name (or dotted nested path) for a method unit.

    A function, a gap, or a class that fits in max_size is one unit. A class
    that is bigger than max_size is split by _class_units. A unit that is
    still bigger than max_size is cut by lines later, by the packer.
    """
    if not isinstance(node, ast.ClassDef):
        return [(first, last, None)]
    if _span_size(starts, text_length, first, last) <= max_size:
        return [(first, last, None)]
    return _class_units(node, first, last, None, starts, text_length, max_size)


def chunk_plain_text(file_path: str, text: str, max_size: int) -> list[Chunk]:
    """Chunk a file that cannot be parsed, using blank lines as the only boundaries.

    Args:
        file_path: Path of the file. It is stored in every chunk.
        text: The full text of the file, exactly as read from disk.
        max_size: The maximum size of a chunk in characters.

    Returns:
        The chunks in file order. Every non-whitespace character is inside
        exactly one chunk. Breadcrumbs are empty, because the file has no
        known structure.

    A paragraph is a run of non-blank lines. The blank lines that follow it
    stay with it. Paragraphs are packed with pack_units, so the size limit
    holds, and a paragraph that is too big is cut by lines, and then by
    characters if a single line is too big.
    """
    starts = build_line_starts(text)
    if not starts:
        return []

    line_count = len(starts)
    is_blank: list[bool] = []
    for line_number in range(line_count):
        start, end = lines_to_span(starts, len(text), line_number, line_number)
        is_blank.append(text[start:end].strip() == "")

    units: list[tuple[int, int, str | None]] = []
    unit_first = 0
    for line_number in range(1, line_count):
        if is_blank[line_number - 1] and not is_blank[line_number]:
            units.append((unit_first, line_number - 1, None))
            unit_first = line_number
    units.append((unit_first, line_count - 1, None))

    chunks: list[Chunk] = []
    for window_start, window_end, _ in pack_units(starts, len(text), units, max_size):
        piece = text[window_start:window_end]
        if piece.strip() == "":
            continue
        chunks.append(
            Chunk(
                file_path=file_path,
                text=piece,
                first_character_index=window_start,
                last_character_index=window_end,
                metadata={"breadcrumb": ""},
            )
        )
    return chunks


def chunk_python(file_path: str, text: str, max_size: int) -> list[Chunk]:
    """Turn the text of one Python file into chunks.

    Args:
        file_path: Path of the file. It is stored in every chunk.
        text: The full text of the file, exactly as read from disk.
        max_size: The maximum size of a chunk in characters.

    Returns:
        The chunks in file order. Every non-whitespace character of the file
        is inside exactly one chunk. Windows that hold only whitespace are
        dropped.
        If the file does not parse, the text goes to the line-based chunker
        for Markdown and plain text, and its chunks are returned instead.
    """
    starts = build_line_starts(text)
    if not starts:
        return []

    tree = parse_python(file_path, text)
    if tree is None:
        return chunk_plain_text(file_path, text, max_size)

    sections = python_sections(top_level_items(tree), len(starts))
    chunks: list[Chunk] = []
    for first, last, node in sections:
        item_name = node.name if isinstance(node, DEFINITION_TYPES) else None
        units = section_units(starts, len(text), first, last, node, max_size)
        for window_start, window_end, labels in pack_units(
            starts, len(text), units, max_size
        ):
            piece = text[window_start:window_end]
            if piece.strip() == "":
                continue
            method_names = [label for label in labels if label is not None]
            chunks.append(
                Chunk(
                    file_path=file_path,
                    text=piece,
                    first_character_index=window_start,
                    last_character_index=window_end,
                    metadata={"breadcrumb": python_breadcrumb(item_name, method_names)}
                )
            )
    return chunks








# ast.Module
# └── body: [
#     └── ast.FunctionDef (name='greet')
#         ├── args: ast.arguments
#         │   └── posonlyargs: []
#         │   └── args: [ast.arg (name='name')]
#         │   └── vararg: None
#         │   └── kwonlyargs: []
#         │   └── kw_defaults: []
#         │   └── kwarg: None
#         │   └── defaults: []
#         ├── body: [
#         │   └── ast.Expr
#         │       └── value: ast.Call
#         │           ├── func: ast.Attribute (print)
#         │           └── args: [ast.Name (name='name')]
#         │
#         ├── decorator_list: []
#         ├── returns: None
#         └── type_comment: None
#     ]
#