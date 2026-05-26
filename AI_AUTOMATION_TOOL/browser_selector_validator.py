import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from selector_registry import resolve_selector


REPORT_PATH = Path("generated_data") / "browser_selector_validation_report.json"


def log_info(message: str) -> None:
    print(f"[INFO] {message}")


def log_success(message: str) -> None:
    print(f"[SUCCESS] {message}")


def log_error(message: str) -> None:
    print(f"[ERROR] {message}")


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _resolve_value(raw_value: Any, testdata: dict[str, Any]) -> str:
    if raw_value is None:
        return ""
    value = str(raw_value)
    if value in testdata:
        return str(testdata[value])
    for key, replacement in testdata.items():
        if isinstance(replacement, (str, int, float)):
            value = value.replace("${" + key + "}", str(replacement))
            value = value.replace("{" + key + "}", str(replacement))
    return value


def _selector(raw_selector: str, testdata: dict[str, Any]) -> str:
    aliases = testdata.get("selectors", {})
    return resolve_selector(raw_selector, aliases if isinstance(aliases, dict) else None)


def _wait_for_page_ready(page) -> None:
    page.wait_for_timeout(300)
    try:
        loading = page.locator("text=/Loading/i")
        if loading.count() > 0:
            loading.first.wait_for(state="hidden", timeout=10000)
    except Exception:
        pass


def _execute_action(page, action_config: dict[str, Any], testdata: dict[str, Any]) -> None:
    selector = _selector(action_config.get("selector") or action_config.get("locator") or "", testdata)
    action = str(action_config.get("action", "")).strip().lower()
    value = _resolve_value(
        action_config.get("value")
        or action_config.get("text")
        or action_config.get("expected")
        or action_config.get("expected_from_testdata"),
        testdata,
    )

    if action in {"fill", "type"}:
        target = page.locator(selector).first
        target.wait_for(state="visible", timeout=10000)
        target.fill(value)
        return
    if action == "click":
        target = page.locator(selector).first
        target.wait_for(state="visible", timeout=10000)
        target.click()
        page.wait_for_timeout(250)
        return
    if action == "click_accept_dialog":
        target = page.locator(selector).first
        target.wait_for(state="visible", timeout=10000)

        def _accept_dialog(dialog):
            dialog.accept(value)

        page.once("dialog", _accept_dialog)
        target.click()
        page.wait_for_timeout(500)
        return
    if action == "select":
        target = page.locator(selector).first
        target.wait_for(state="attached", timeout=10000)
        target.select_option(value)
        page.wait_for_timeout(150)
        return
    if action == "check":
        page.locator(selector).first.check()
        return
    if action == "uncheck":
        page.locator(selector).first.uncheck()
        return
    if action == "assert_visible":
        page.locator(selector).first.wait_for(state="visible", timeout=10000)
        return
    if action == "assert_text":
        actual = _normalize_text(page.locator(selector).first.inner_text())
        assert _normalize_text(value) in actual
        return
    if action == "assert_url":
        page.wait_for_url(f"**{value}**", timeout=10000)
        assert value in page.url
        return
    if action == "assert_value":
        actual = _normalize_text(page.locator(selector).first.input_value())
        assert actual == _normalize_text(value)
        return
    raise ValueError(f"Unsupported Playwright action: {action}")


def _execute_assertions(page, testdata: dict[str, Any]) -> None:
    assertions = testdata.get("assertions", [])
    if not assertions:
        raise ValueError("Testcase has no executable assertions.")
    _wait_for_page_ready(page)
    for assertion in assertions:
        if not isinstance(assertion, dict):
            continue
        selector = _selector(assertion.get("selector") or "body", testdata)
        assertion_type = str(assertion.get("assertion_type", "text")).strip().lower()
        expected = _resolve_value(assertion.get("expected", ""), testdata)
        if assertion_type == "visible":
            page.locator(selector).first.wait_for(state="visible", timeout=10000)
        elif assertion_type == "url":
            assert expected in page.url
        elif assertion_type == "value":
            actual = _normalize_text(page.locator(selector).first.input_value())
            assert actual == _normalize_text(expected)
        else:
            actual = _normalize_text(page.locator(selector).first.inner_text())
            assert _normalize_text(expected) in actual


def validate_testcases_in_browser(testcases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not config.ENABLE_BROWSER_SELECTOR_VALIDATION:
        log_info("Browser selector validation is disabled.")
        return testcases

    from playwright.sync_api import sync_playwright

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total": len(testcases),
        "valid": 0,
        "invalid": 0,
        "errors": [],
    }
    headless = config.BROWSER_SELECTOR_VALIDATION_HEADLESS
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        try:
            for testcase in testcases:
                name = str(testcase.get("name", ""))
                context = browser.new_context()
                page = context.new_page()
                try:
                    testdata = testcase.get("testdata", {})
                    if not isinstance(testdata, dict):
                        raise ValueError("testdata must be an object.")
                    target_url = str(testdata.get("target_url") or config.TARGET_APPLICATION_URL or "").strip()
                    if not target_url:
                        raise ValueError("target_url is missing.")
                    page.goto(target_url, wait_until="domcontentloaded")
                    _wait_for_page_ready(page)
                    actions = testdata.get("actions", [])
                    if not isinstance(actions, list) or not actions:
                        raise ValueError("actions must be a non-empty list.")
                    for action_config in actions:
                        if isinstance(action_config, dict):
                            _execute_action(page, action_config, testdata)
                    _execute_assertions(page, testdata)
                    report["valid"] += 1
                except Exception as exc:
                    report["invalid"] += 1
                    report["errors"].append({"testcase": name, "reason": str(exc)})
                finally:
                    context.close()
        finally:
            browser.close()

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if report["invalid"]:
        log_error(f"Browser selector validation failed for {report['invalid']} testcase(s). See {REPORT_PATH}.")
        raise ValueError("Browser selector validation failed before TestLink upload.")
    log_success(f"Browser selector validation passed for {report['valid']} testcase(s). See {REPORT_PATH}.")
    return testcases
