import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


JSON_PATH = Path("generated_data") / "traceability_matrix.json"
CSV_PATH = Path("generated_data") / "traceability_matrix.csv"


def log_success(message: str) -> None:
    print(f"[SUCCESS] {message}")


def _extract_requirement_ids(text: str) -> list[str]:
    ids = re.findall(r"\b(?:OBJ|REQ|FR|NFR|BRD|FRD|HLD|LLD)-?\d+\b", text, flags=re.IGNORECASE)
    seen = []
    for item in ids:
        normalized = item.upper()
        if normalized not in seen:
            seen.append(normalized)
    return seen[:8]


def _module_for_testcase(testcase: dict[str, Any]) -> str:
    name = str(testcase.get("name", "")).lower()
    summary = str(testcase.get("summary", "")).lower()
    text = f"{name} {summary}"
    if "placeholder" in text:
        return "Placeholder Registry"
    if "document" in text:
        return "Documents"
    if "marketplace" in text:
        return "Marketplace"
    if "audit" in text:
        return "Audit Log"
    if "import" in text:
        return "Template Import"
    if "filter" in text or "search" in text:
        return "Template Search/Filters"
    return "Templates"


def _route_for_testcase(testcase: dict[str, Any]) -> str:
    target_url = str(testcase.get("testdata", {}).get("target_url", ""))
    match = re.match(r"https?://[^/]+(?P<path>/.*)?", target_url)
    return match.group("path") if match and match.group("path") else target_url


def _source_files_for_module(module: str, source_analysis: dict[str, Any] | None) -> list[str]:
    files = source_analysis.get("files", []) if isinstance(source_analysis, dict) else []
    if not isinstance(files, list):
        return []
    keywords = {
        "Placeholder Registry": ["placeholder"],
        "Documents": ["document"],
        "Marketplace": ["marketplace"],
        "Audit Log": ["audit"],
        "Template Import": ["import", "template"],
        "Template Search/Filters": ["template"],
        "Templates": ["template"],
    }.get(module, [module.lower()])
    matches = []
    for item in files:
        path = str(item.get("path", "") if isinstance(item, dict) else "")
        lowered = path.lower()
        if any(keyword.lower() in lowered for keyword in keywords):
            matches.append(path)
        if len(matches) >= 5:
            break
    return matches


def generate_traceability_matrix(
    testcases: list[dict[str, Any]],
    requirement: str,
    design: str,
    source_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requirement_ids = _extract_requirement_ids(requirement)
    design_ids = _extract_requirement_ids(design)
    rows = []
    for index, testcase in enumerate(testcases, start=1):
        module = _module_for_testcase(testcase)
        route = _route_for_testcase(testcase)
        rows.append(
            {
                "index": index,
                "testcase_name": testcase.get("name", ""),
                "module": module,
                "route": route,
                "requirement_refs": requirement_ids,
                "design_refs": design_ids,
                "source_files": _source_files_for_module(module, source_analysis),
                "automation_status": "automated",
                "expected": testcase.get("testdata", {}).get("expected", ""),
            }
        )

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_testcases": len(testcases),
        "rows": rows,
    }
    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    JSON_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with CSV_PATH.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "index",
                "testcase_name",
                "module",
                "route",
                "requirement_refs",
                "design_refs",
                "source_files",
                "automation_status",
                "expected",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **row,
                    "requirement_refs": "; ".join(row["requirement_refs"]),
                    "design_refs": "; ".join(row["design_refs"]),
                    "source_files": "; ".join(row["source_files"]),
                }
            )
    log_success(f"Traceability matrix saved to {JSON_PATH} and {CSV_PATH}.")
    return payload
