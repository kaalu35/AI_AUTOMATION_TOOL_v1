import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from github import Github, GithubException

import config


SOURCE_ANALYSIS_PATH = Path("generated_data") / "source_analysis.json"
INCLUDED_EXTENSIONS = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".json",
    ".html",
    ".css",
    ".py",
    ".java",
    ".go",
    ".md",
}
SKIP_PATH_PARTS = {
    ".git",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".next",
    ".vite",
    "target",
    "__pycache__",
}


def log_info(message: str) -> None:
    print(f"[INFO] {message}")


def log_success(message: str) -> None:
    print(f"[SUCCESS] {message}")


def log_error(message: str) -> None:
    print(f"[ERROR] {message}")


def _repo_full_name() -> str:
    if "/" in config.REPO_NAME:
        return config.REPO_NAME
    if not config.GITHUB_USERNAME:
        raise ValueError("GITHUB_USERNAME is required when REPO_NAME is not owner/repo.")
    return f"{config.GITHUB_USERNAME}/{config.REPO_NAME}"


def _is_interesting_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    parts = {part.lower() for part in normalized.split("/")}
    if parts & SKIP_PATH_PARTS:
        return False
    if Path(normalized).suffix.lower() not in INCLUDED_EXTENSIONS:
        return False
    if not config.SOURCE_ANALYSIS_PATHS:
        return True
    return any(normalized.startswith(root.rstrip("/") + "/") or normalized == root.rstrip("/") for root in config.SOURCE_ANALYSIS_PATHS)


def _unique(values: list[str], limit: int = 80) -> list[str]:
    seen = set()
    output = []
    for value in values:
        cleaned = re.sub(r"\s+", " ", str(value or "").strip())
        if not cleaned or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        output.append(cleaned)
        if len(output) >= limit:
            break
    return output


def _extract_facts(path: str, text: str) -> dict[str, list[str]]:
    routes = re.findall(r"""['"`](/(?:[A-Za-z0-9_./:{-]+))['"`]""", text)
    routes += re.findall(r"""path\s*[:=]\s*['"`]([^'"`]+)['"`]""", text)
    labels = re.findall(r""">\s*([^<>{}\n]{2,60})\s*<""", text)
    labels += re.findall(r"""(?:label|title|placeholder|aria-label|name)\s*[:=]\s*['"`]([^'"`]{2,80})['"`]""", text)
    buttons = re.findall(r"""<button[^>]*>\s*([^<>{}\n]{2,60})\s*</button>""", text, flags=re.IGNORECASE)
    selectors = re.findall(r"""data-testid\s*=\s*['"`]([^'"`]+)['"`]""", text)
    selectors += re.findall(r"""id\s*=\s*['"`]([^'"`]+)['"`]""", text)
    inputs = re.findall(r"""<input[^>]*(?:name|id|placeholder)\s*=\s*['"`]([^'"`]+)['"`]""", text, flags=re.IGNORECASE)
    api_endpoints = re.findall(r"""['"`]((?:/api|api/)[^'"`\s]+)['"`]""", text)
    validations = [
        value
        for value in re.findall(r"""['"`]([^'"`]*(?:required|invalid|error|failed|must|cannot)[^'"`]*)['"`]""", text, flags=re.IGNORECASE)
        if 4 <= len(value) <= 160
    ]
    components = []
    if Path(path).suffix.lower() in {".tsx", ".jsx", ".ts", ".js"}:
        components += re.findall(r"""(?:function|class)\s+([A-Z][A-Za-z0-9_]*)""", text)
        components += re.findall(r"""const\s+([A-Z][A-Za-z0-9_]*)\s*=""", text)

    return {
        "routes": _unique(routes),
        "labels": _unique(labels),
        "buttons": _unique(buttons),
        "selectors": _unique(selectors),
        "inputs": _unique(inputs),
        "api_endpoints": _unique(api_endpoints),
        "validations": _unique(validations),
        "components": _unique(components),
    }


def _empty_analysis(error: str = "") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "enabled": bool(config.SOURCE_ANALYSIS_ENABLED),
        "source_hash": "disabled" if not config.SOURCE_ANALYSIS_ENABLED else "unavailable",
        "files_scanned": 0,
        "files": [],
        "facts": {
            "routes": [],
            "labels": [],
            "buttons": [],
            "selectors": [],
            "inputs": [],
            "api_endpoints": [],
            "validations": [],
            "components": [],
        },
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    if error:
        payload["error"] = error
    return payload


def analyze_github_source() -> dict[str, Any]:
    if not config.SOURCE_ANALYSIS_ENABLED:
        log_info("Source analysis skipped because SOURCE_ANALYSIS_ENABLED=false.")
        return _empty_analysis()

    try:
        repo = Github(config.GITHUB_TOKEN).get_repo(_repo_full_name())
        tree = repo.get_git_tree(config.GITHUB_BRANCH, recursive=True).tree
        candidates = [
            item.path
            for item in tree
            if getattr(item, "type", "") == "blob" and _is_interesting_path(str(item.path))
        ][: config.SOURCE_ANALYSIS_MAX_FILES]

        digest = hashlib.sha256()
        facts: dict[str, list[str]] = {
            "routes": [],
            "labels": [],
            "buttons": [],
            "selectors": [],
            "inputs": [],
            "api_endpoints": [],
            "validations": [],
            "components": [],
        }
        files = []
        skipped = 0

        for path in candidates:
            try:
                blob = repo.get_contents(path, ref=config.GITHUB_BRANCH)
                content_bytes = blob.decoded_content
                digest.update(path.encode("utf-8"))
                digest.update(content_bytes)
                text = content_bytes.decode("utf-8", errors="ignore")
                file_facts = _extract_facts(path, text[:120000])
                for key, values in file_facts.items():
                    facts[key].extend(values)
                files.append(
                    {
                        "path": path,
                        "sha": getattr(blob, "sha", ""),
                        "size": getattr(blob, "size", len(content_bytes)),
                    }
                )
            except Exception as exc:
                skipped += 1
                log_error(f"Source analysis skipped file '{path}': {exc}")

        compact_facts = {key: _unique(values, limit=120) for key, values in facts.items()}
        analysis = {
            "enabled": True,
            "repo": repo.full_name,
            "branch": config.GITHUB_BRANCH,
            "source_hash": digest.hexdigest() if files else "empty",
            "paths": config.SOURCE_ANALYSIS_PATHS,
            "files_scanned": len(files),
            "files_skipped": skipped,
            "files": files,
            "facts": compact_facts,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        SOURCE_ANALYSIS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SOURCE_ANALYSIS_PATH.write_text(json.dumps(analysis, indent=2), encoding="utf-8")
        log_success(
            f"Source analysis completed. Scanned {len(files)} file(s), "
            f"hash {analysis['source_hash'][:12]}."
        )
        return analysis
    except GithubException as exc:
        message = f"GitHub source analysis API error: {exc.data if hasattr(exc, 'data') else exc}"
        log_error(message)
        return _empty_analysis(message)
    except Exception as exc:
        message = f"Source analysis failed: {exc}"
        log_error(message)
        return _empty_analysis(message)

