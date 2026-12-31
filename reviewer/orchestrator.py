import asyncio
import os
from typing import Dict, List, Set, Tuple

from github import Github
from openai import AsyncOpenAI

from reviewer.agents.critique import run_critique_agent
from reviewer.agents.quality import run_quality_agent
from reviewer.agents.security import run_security_agent
from reviewer.config import ReviewerConfig
from reviewer.diff import build_numbered_context, commentable_lines
from reviewer.github_client import detect_language, should_skip_file
from reviewer.models import Finding


def compute_complexity(source: str) -> str:
    try:
        from radon.complexity import cc_visit
        results = cc_visit(source)
        if not results:
            return "Cyclomatic complexity: N/A"
        lines = [f"  {r.name}: {r.complexity}" for r in sorted(results, key=lambda r: -r.complexity)]
        return "Cyclomatic complexity scores:\n" + "\n".join(lines)
    except Exception:
        return "Cyclomatic complexity: could not compute"


async def _analyze_file(
    client: AsyncOpenAI,
    filename: str,
    patch: str,
    file_content: str,
    config: ReviewerConfig,
    skipped: list,
    language: str = "python",
    focus: Set[int] | None = None,
) -> List[Finding]:
    context, truncated = build_numbered_context(
        file_content, patch, config.context_window_lines, config.token_budget_per_file, focus
    )
    if context is None:
        skipped.append(filename)
        return []
    if truncated:
        skipped.append(f"{filename} (partly reviewed)")

    complexity_summary = compute_complexity(file_content) if language == "python" else "Complexity scoring: N/A (non-Python file)"

    quality_task = run_quality_agent(client, filename, context, complexity_summary, config, language)
    security_task = run_security_agent(client, filename, context, patch, config, language)

    results = await asyncio.gather(quality_task, security_task, return_exceptions=True)

    findings = []
    for result in results:
        if not isinstance(result, Exception):
            findings.extend(result)
    for f in findings:
        f.code, _ = build_numbered_context(file_content, patch, 5, 500, {f.line_number})
    return findings


async def run_pipeline(
    pr_number: int,
    repo_name: str,
    base_sha: str,
    head_sha: str,
    config: ReviewerConfig,
) -> Tuple[List[Finding], List[str], Dict[str, Set[int]]]:
    """Return (findings, skipped_files, {filename: lines that accept an inline comment})."""
    g = Github(os.environ["GITHUB_TOKEN"])
    client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])

    repo = g.get_repo(repo_name)
    pr = repo.get_pull(pr_number)

    skipped_files: List[str] = []
    file_tasks = []

    pr_files = list(pr.get_files())
    commentable = {f.filename: commentable_lines(f.patch or "") for f in pr_files}

    for f in pr_files:
        if should_skip_file(f.filename, config):
            print(f"[orchestrator] Skipping {f.filename}")
            continue
        try:
            file_content = repo.get_contents(f.filename, ref=head_sha).decoded_content.decode("utf-8")
        except Exception:
            skipped_files.append(f.filename)
            continue

        language = detect_language(f.filename, config) or "python"
        print(f"[orchestrator] Queuing {f.filename} (language={language})")
        file_tasks.append(
            _analyze_file(client, f.filename, f.patch or "", file_content, config, skipped_files, language)
        )

    results = await asyncio.gather(*file_tasks, return_exceptions=True)

    all_findings: List[Finding] = []
    for result in results:
        if not isinstance(result, Exception):
            all_findings.extend(result)

    all_findings = [f for f in all_findings if f.severity in config.severity_filter]

    # Critique loop with re-run cap
    reruns = 0
    while True:
        all_findings = await run_critique_agent(client, all_findings, config)

        if not all_findings:
            break

        avg_confidence = sum(f.confidence for f in all_findings) / len(all_findings)
        if avg_confidence >= config.rerun_threshold or reruns >= config.max_reruns:
            break

        reruns += 1

        # Re-run agents focused on previously flagged lines
        flagged_by_file: dict = {}
        for f in all_findings:
            flagged_by_file.setdefault(f.filename, []).append(f.line_number)

        rerun_tasks = []
        for pf in pr_files:
            focus = set(flagged_by_file.get(pf.filename, [])) & commentable[pf.filename]
            if not focus:
                continue
            try:
                file_content = repo.get_contents(pf.filename, ref=head_sha).decoded_content.decode("utf-8")
                language = detect_language(pf.filename, config) or "python"
                rerun_tasks.append(
                    _analyze_file(
                        client, pf.filename, pf.patch or "", file_content, config, [], language, focus
                    )
                )
            except Exception:
                continue

        if rerun_tasks:
            rerun_results = await asyncio.gather(*rerun_tasks, return_exceptions=True)
            rerun_findings: List[Finding] = []
            for result in rerun_results:
                if not isinstance(result, Exception):
                    rerun_findings.extend(result)

            # Merge: keep highest confidence per (filename, line_number, agent)
            existing = {(f.filename, f.line_number, f.agent): f for f in all_findings}
            for rf in rerun_findings:
                key = (rf.filename, rf.line_number, rf.agent)
                if key not in existing or rf.confidence > existing[key].confidence:
                    existing[key] = rf
            all_findings = list(existing.values())

    return all_findings, skipped_files, commentable
