import asyncio
import os
import sys

from github import Github

from reviewer.config import load_config
from reviewer.github_client import post_review
from reviewer.orchestrator import run_pipeline
from reviewer.synthesizer import blocking_findings, build_summary_body, split_by_diff, synthesize


async def main() -> int:
    pr_number = int(os.environ["PR_NUMBER"])
    repo_name = os.environ["REPO"]
    base_sha = os.environ["BASE_SHA"]
    head_sha = os.environ["HEAD_SHA"]

    config = load_config()
    print(f"[reviewer] PR #{pr_number} on {repo_name}")
    print(f"[reviewer] Languages: {config.languages}")
    print(f"[reviewer] Mode: {config.reviewer_mode}")

    findings, skipped_files, commentable = await run_pipeline(pr_number, repo_name, base_sha, head_sha, config)
    print(f"[reviewer] Total findings before synthesis: {len(findings)}")
    for f in findings:
        print(f"[reviewer]   [{f.agent}][{f.severity}] {f.filename}:{f.line_number} confidence={f.confidence:.2f} — {f.title}")
    if skipped_files:
        print(f"[reviewer] Skipped files: {skipped_files}")

    in_diff, outside_diff = split_by_diff(findings, commentable)
    inline, low_conf, truncated = synthesize(in_diff, config)
    print(f"[reviewer] Inline: {len(inline)}, Low-confidence: {len(low_conf)}, Truncated: {truncated}, Outside diff: {len(outside_diff)}")

    summary = build_summary_body(inline, low_conf, skipped_files, truncated, outside_diff)

    g = Github(os.environ["GITHUB_TOKEN"])
    repo = g.get_repo(repo_name)
    pr = repo.get_pull(pr_number)
    post_review(repo, pr, head_sha, inline, summary)
    print("[reviewer] Review posted successfully.")

    blocking = blocking_findings(inline, config)
    if blocking:
        print(f"[reviewer] Exiting with code 1 — {len(blocking)} blocking issue(s) found.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
