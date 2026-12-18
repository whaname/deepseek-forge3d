"""Human- and CI-friendly QA rendering."""

from __future__ import annotations

from typing import Any

from ..schema import QAReport


def report_to_markdown(report: QAReport, title: str = "Forge3D QA report") -> str:
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"# {title}",
        "",
        f"**Status:** {status} · **Score:** {report.score:.3f} / threshold {report.threshold:.2f} · **Profile:** `{report.profile}`",
        "",
        "| Check | Score | Weight | Passed | Detail |",
        "|---|---:|---:|:---:|---|",
    ]
    for check in report.checks:
        mark = "yes" if check.passed else "no"
        lines.append(
            f"| {check.name} | {check.score:.3f} | {check.weight:.2f} | {mark} | {check.detail} |"
        )
    lines.append("")
    if report.findings:
        lines.append("## Findings")
        lines.append("")
        for finding in report.findings:
            node = f" `{finding.node}`" if finding.node else ""
            lines.append(f"- **[{finding.severity}] {finding.code}**{node}: {finding.message}")
            if finding.suggestion:
                lines.append(f"  - Suggestion: {finding.suggestion}")
    else:
        lines.append("No findings.")
    if report.suggested_repairs:
        lines += ["", "## Suggested repairs", "", ", ".join(f"`{a}`" for a in report.suggested_repairs)]
    lines += ["", "## Metrics", "", "```json", _pretty(report.metrics), "```", ""]
    return "\n".join(lines)


def report_to_dict(report: QAReport) -> dict[str, Any]:
    return report.model_dump(mode="json")


def _pretty(data: dict[str, Any]) -> str:
    import json

    return json.dumps(data, ensure_ascii=False, indent=2, default=str)
