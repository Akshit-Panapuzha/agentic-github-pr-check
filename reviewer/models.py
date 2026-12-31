import hashlib
from dataclasses import dataclass, field
from typing import List


@dataclass
class Finding:
    filename: str
    line_number: int
    agent: str        # "quality" | "security"
    severity: str     # "critical" | "high" | "medium" | "low"
    title: str
    explanation: str
    suggestion: str
    confidence: float = 0.0
    code: str = ""    # numbered source around the line, for the critique agent
    id: str = field(default="")

    def __post_init__(self):
        if not self.id:
            raw = f"{self.filename}{self.line_number}{self.agent}{self.title}"
            self.id = hashlib.md5(raw.encode()).hexdigest()[:12]


def parse_findings(items: list, filename: str, agent: str) -> List[Finding]:
    """Build findings from model output, tolerating missing or malformed fields."""
    findings = []
    for d in items:
        if not isinstance(d, dict):
            continue
        try:
            line_number = int(d.get("line_number") or 0)
        except (TypeError, ValueError):
            line_number = 0
        findings.append(
            Finding(
                filename=filename,  # the model only ever sees one file; don't trust its spelling
                line_number=line_number,
                agent=agent,
                severity=d.get("severity", "low"),
                title=d.get("title", ""),
                explanation=d.get("explanation", ""),
                suggestion=d.get("suggestion", ""),
            )
        )
    return findings
