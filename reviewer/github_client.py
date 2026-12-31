import fnmatch
import os
from typing import List

from github import Github
from github.PullRequest import PullRequest
from github.Repository import Repository

from reviewer.config import ReviewerConfig
from reviewer.models import Finding


_LANGUAGE_EXTENSIONS = {
    "python": {".py"},
    "csharp": {".cs", ".csproj"},
}

_DEPENDENCY_FILES = {
    "python": {"requirements.txt", "pyproject.toml"},
    "csharp": set(),
}


def detect_language(filename: str, config: ReviewerConfig) -> str | None:
    """Return the language for a file, or None if it should be skipped."""
    basename = os.path.basename(filename)
    _, ext = os.path.splitext(filename)

    for lang in config.languages:
        if basename in _DEPENDENCY_FILES.get(lang, set()):
            return lang
        if ext in _LANGUAGE_EXTENSIONS.get(lang, set()):
            return lang
    return None


def should_skip_file(filename: str, config: ReviewerConfig) -> bool:
    for pattern in config.ignore_paths:
        if filename.startswith(pattern) or fnmatch.fnmatch(filename, pattern):
            return True
    return detect_language(filename, config) is None


def post_review(
    repo: Repository,
    pr: PullRequest,
    head_sha: str,
    inline_findings: List[Finding],
    summary_body: str,
) -> None:
    """Post a single batched GitHub PR Review."""
    commit = repo.get_commit(head_sha)
    comments = [
        {
            "path": f.filename,
            "line": f.line_number,
            "side": "RIGHT",
            "body": f"**[{f.agent.upper()} | {f.severity.upper()}] {f.title}**\n\n{f.explanation}\n\n> {f.suggestion}",
        }
        for f in inline_findings
    ]
    pr.create_review(
        commit=commit,
        body=summary_body,
        event="COMMENT",
        comments=comments,
    )
