"""Helpers that map a GitHub patch onto real line numbers in the new version of a file."""
import re
from typing import Dict, Iterator, Set, Tuple


def _new_side_lines(patch: str) -> Iterator[Tuple[int, str, bool]]:
    """Yield (line_number, content, is_added) for every line of the new file shown in the patch."""
    current_line = 0
    for line in patch.split("\n"):
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            if match:
                current_line = int(match.group(1)) - 1
        elif line.startswith(("-", "\\")):
            continue  # removed line, or "\ No newline at end of file"
        elif line:
            current_line += 1
            yield current_line, line[1:], line.startswith("+")


def parse_added_lines(patch: str) -> Dict[int, str]:
    """Return {line_number: content} for added lines only."""
    return {n: text for n, text, added in _new_side_lines(patch) if added}


def commentable_lines(patch: str) -> Set[int]:
    """Lines GitHub accepts an inline comment on: added and context lines inside the diff."""
    return {n for n, _, _ in _new_side_lines(patch)}


def _render(lines: list, added: Dict[int, str], targets: Set[int], window: int) -> str:
    wanted = sorted({
        n for t in targets for n in range(max(1, t - window), min(len(lines), t + window) + 1)
    })
    rows = []
    previous = None
    for n in wanted:
        if previous is not None and n != previous + 1:
            rows.append("...")
        rows.append(f"{'+' if n in added else ' '}{n:>6} | {lines[n - 1].rstrip()}")
        previous = n
    return "\n".join(rows)


def build_numbered_context(
    file_content: str,
    patch: str,
    window: int,
    token_budget: int,
    focus: Set[int] | None = None,
) -> Tuple[str | None, bool]:
    """Return (context, truncated): the changed lines and their surroundings, with line numbers.

    The window shrinks before any changed line is dropped. `focus` limits the context to
    the area around those lines.
    """
    added = parse_added_lines(patch)
    if not any(text.strip() for text in added.values()):
        return None, False

    lines = file_content.split("\n")
    targets = focus if focus is not None else set(added)
    max_chars = token_budget * 4

    context = ""
    for size in sorted({window, min(window, 3), 0}, reverse=True):
        context = _render(lines, added, targets, size)
        if len(context) <= max_chars:
            return context, False

    cut = context.rfind("\n", 0, max_chars)
    return context[:cut if cut > 0 else max_chars], True
