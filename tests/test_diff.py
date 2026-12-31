from reviewer.diff import build_numbered_context, commentable_lines, parse_added_lines

PATCH = "@@ -10,3 +10,4 @@\n ten\n-old eleven\n+new eleven\n+new twelve\n thirteen"


def make_file(n=100):
    lines = [f"line {i}" for i in range(1, n + 1)]
    lines[9:13] = ["ten", "new eleven", "new twelve", "thirteen"]
    return "\n".join(lines)


def test_commentable_lines_are_added_and_context_lines_only():
    assert commentable_lines(PATCH) == {10, 11, 12, 13}


def test_commentable_lines_ignores_no_newline_marker():
    patch = "@@ -1,1 +1,1 @@\n-a\n\\ No newline at end of file\n+b\n\\ No newline at end of file"
    assert commentable_lines(patch) == {1}
    assert parse_added_lines(patch) == {1: "b"}


def test_added_line_starting_with_plus_plus_is_still_added():
    assert parse_added_lines("@@ -1,1 +1,2 @@\n a\n+++i;") == {2: "++i;"}


def test_commentable_lines_empty_patch():
    assert commentable_lines("") == set()


def test_context_uses_real_line_numbers_and_marks_added_lines():
    context, truncated = build_numbered_context(make_file(), PATCH, window=2, token_budget=5000)
    rows = context.split("\n")
    assert "+    11 | new eleven" in rows
    assert "+    12 | new twelve" in rows
    assert "     10 | ten" in rows
    assert "      9 | line 9" in rows
    assert not any("line 50" in r for r in rows)
    assert truncated is False


def test_context_marks_gaps_between_hunks():
    patch = "@@ -2,1 +2,1 @@\n-x\n+line 2\n@@ -80,1 +80,1 @@\n-x\n+line 80"
    context, _ = build_numbered_context(make_file(), patch, window=1, token_budget=5000)
    assert "..." in context.split("\n")


def test_context_narrows_window_before_dropping_changed_lines():
    context, truncated = build_numbered_context(make_file(), PATCH, window=80, token_budget=60)
    assert "new eleven" in context and "new twelve" in context
    assert "line 90" not in context
    assert truncated is False


def test_context_reports_truncation_when_changes_exceed_budget():
    body = [f"added {i}" for i in range(1, 501)]
    patch = "@@ -0,0 +1,500 @@\n" + "\n".join("+" + b for b in body)
    context, truncated = build_numbered_context("\n".join(body), patch, window=20, token_budget=100)
    assert truncated is True
    assert len(context) // 4 <= 100


def test_context_is_none_when_nothing_added():
    assert build_numbered_context("a\nb", "@@ -1,3 +1,2 @@\n a\n-gone\n b", 20, 5000) == (None, False)
