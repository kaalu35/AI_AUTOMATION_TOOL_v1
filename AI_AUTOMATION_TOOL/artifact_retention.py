from pathlib import Path

import config


def log_info(message: str) -> None:
    print(f"[INFO] {message}")


def _delete_old_files(folder: Path, pattern: str, keep: int) -> int:
    if keep <= 0 or not folder.exists():
        return 0
    files = sorted(
        [path for path in folder.glob(pattern) if path.is_file()],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    deleted = 0
    for path in files[keep:]:
        try:
            path.unlink()
            deleted += 1
        except OSError:
            pass
    return deleted


def cleanup_old_artifacts() -> None:
    if not config.ENABLE_ARTIFACT_RETENTION_CLEANUP:
        return

    deleted = 0
    artifact_dir = Path("generated_tests") / "artifacts"
    deleted += _delete_old_files(artifact_dir / "logs", "*.log", config.ARTIFACT_RETENTION_KEEP_FILES)
    deleted += _delete_old_files(artifact_dir / "screenshots", "*.png", config.ARTIFACT_RETENTION_KEEP_FILES)
    deleted += _delete_old_files(artifact_dir / "videos", "*.webm", config.ARTIFACT_RETENTION_KEEP_FILES)

    runs_dir = Path("reports") / "runs"
    deleted += _delete_old_files(runs_dir, "*.html", config.REPORT_RETENTION_KEEP_RUNS)
    deleted += _delete_old_files(runs_dir, "*.json", config.REPORT_RETENTION_KEEP_RUNS)
    deleted += _delete_old_files(runs_dir, "*.jsonl", config.REPORT_RETENTION_KEEP_RUNS)

    if deleted:
        log_info(f"Artifact retention cleanup removed {deleted} old file(s).")
