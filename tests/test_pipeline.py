"""End-to-end over the real pipeline with OpenAI and GitHub faked."""
import json
from unittest.mock import AsyncMock, MagicMock, patch as mock_patch

import pytest

from reviewer import main as main_mod

PATCH = "@@ -10,3 +10,4 @@\n ten\n-old eleven\n+new eleven\n+new twelve\n thirteen"
CONTENT = "\n".join(
    [f"line {i}" for i in range(1, 10)] + ["ten", "new eleven", "new twelve", "thirteen"]
    + [f"line {i}" for i in range(14, 60)]
)


def finding(line, severity="critical", title="Issue", filename="src/App.cs"):
    return {"filename": filename, "line_number": line, "agent": "quality", "severity": severity,
            "title": title, "explanation": "why", "suggestion": "fix"}


def fake_openai(findings, confidence):
    async def create(**kwargs):
        system, user = (m["content"] for m in kwargs["messages"])
        if '"scores"' in system:
            sent = json.loads(user)["findings"]
            client.critique_payload = sent
            body = {"scores": [{"finding_id": f["id"], "confidence": confidence} for f in sent]}
        elif "security engineer" in system:
            body = {"findings": []}
        else:
            client.quality_prompt = user
            body = {"findings": findings}
        return MagicMock(choices=[MagicMock(message=MagicMock(content=json.dumps(body)))])

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=create)
    return client


async def run(monkeypatch, findings, confidence=0.95, patch=PATCH):
    for k, v in {"PR_NUMBER": "1", "REPO": "o/r", "BASE_SHA": "b", "HEAD_SHA": "h",
                 "GITHUB_TOKEN": "t", "OPENAI_API_KEY": "k"}.items():
        monkeypatch.setenv(k, v)
    f = MagicMock(filename="src/App.cs", patch=patch)
    f.filename = "src/App.cs"
    pr = MagicMock()
    pr.get_files.return_value = [f]
    repo = MagicMock()
    repo.get_pull.return_value = pr
    repo.get_contents.return_value.decoded_content = CONTENT.encode()
    gh = MagicMock()
    gh.get_repo.return_value = repo
    client = fake_openai(findings, confidence)
    with mock_patch("reviewer.main.Github", return_value=gh), \
         mock_patch("reviewer.orchestrator.Github", return_value=gh), \
         mock_patch("reviewer.orchestrator.AsyncOpenAI", return_value=client):
        code = await main_mod.main()
    pr.create_review.assert_called_once()
    return code, pr.create_review.call_args.kwargs, client


async def test_finding_outside_diff_goes_to_summary_not_inline(monkeypatch):
    code, review, _ = await run(monkeypatch, [finding(1, title="Guessed line"), finding(11, title="Real line")])
    assert [(c["path"], c["line"], c["side"]) for c in review["comments"]] == [("src/App.cs", 11, "RIGHT")]
    assert "Guessed line" in review["body"]
    assert code == 1


async def test_only_outside_diff_does_not_fail_check(monkeypatch):
    code, review, _ = await run(monkeypatch, [finding(1, title="Guessed line")])
    assert review["comments"] == []
    assert "No issues found" not in review["body"]
    assert code == 0


@pytest.mark.parametrize("severity,confidence,expected", [
    ("critical", 0.95, 1), ("critical", 0.7, 0), ("high", 0.95, 0), ("medium", 0.95, 0),
])
async def test_fails_only_on_high_confidence_critical(monkeypatch, severity, confidence, expected):
    code, review, _ = await run(monkeypatch, [finding(12, severity=severity)], confidence)
    assert len(review["comments"]) == 1
    assert code == expected


async def test_no_findings_passes(monkeypatch):
    code, review, _ = await run(monkeypatch, [])
    assert code == 0 and "No issues found" in review["body"]


async def test_unusable_line_number_does_not_lose_other_findings(monkeypatch):
    code, review, _ = await run(monkeypatch, [finding(None, title="No line"), finding(11, title="Real line")])
    assert len(review["comments"]) == 1
    assert "No line" in review["body"]


async def test_wrong_filename_from_model_is_replaced(monkeypatch):
    _, review, _ = await run(monkeypatch, [finding(11, filename="App.cs")])
    assert review["comments"][0]["path"] == "src/App.cs"


async def test_model_sees_numbered_lines_and_critique_sees_code(monkeypatch):
    _, _, client = await run(monkeypatch, [finding(11)])
    assert "+    11 | new eleven" in client.quality_prompt
    assert "new eleven" in client.critique_payload[0]["code"]


async def test_rerun_context_keeps_line_numbers(monkeypatch):
    _, _, client = await run(monkeypatch, [finding(11)], confidence=0.2)
    assert client.chat.completions.create.await_count > 3
    assert "+    11 | new eleven" in client.quality_prompt


async def test_binary_or_oversized_file_without_patch_does_not_crash(monkeypatch):
    code, review, _ = await run(monkeypatch, [finding(11)], patch=None)
    assert code == 0 and review["comments"] == []
