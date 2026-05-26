import re
from pathlib import Path

import config
from data_loader import load_testcases_from_testlink
from testcase_reviewer import write_selector_validation_report


def _project_slug() -> str:
    raw_name = config.REPO_NAME.split("/")[-1] if config.REPO_NAME else "application"
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw_name).strip("_").lower()
    return slug or "application"


GENERATED_TEST_PATH = Path("generated_tests") / f"test_{_project_slug()}_generated.py"


def log_success(message: str) -> None:
    print(f"[SUCCESS] {message}")


def _build_generic_test_code() -> str:
    project_name = config.REPO_NAME.split("/")[-1] if config.REPO_NAME else "Application"
    default_target_url = config.TARGET_APPLICATION_URL or ""
    return f'''import json
import os
import re
import traceback
from urllib import request
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

from data_loader import load_testcases_from_testlink
from mantisbt_reporter import sync_issue_for_test_result
from selector_registry import resolve_selector
from testlink_results import upload_execution_result


PROJECT_NAME = {project_name!r}
DEFAULT_TARGET_URL = {default_target_url!r}
ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
SCREENSHOT_DIR = ARTIFACT_DIR / "screenshots"
VIDEO_DIR = ARTIFACT_DIR / "videos"
LOG_DIR = ARTIFACT_DIR / "logs"


def _safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("_")[:120] or "testcase"


def _load_runtime_testcases() -> list[dict]:
    # Runtime fetch: TestLink remains the source of truth for current testcase data.
    return load_testcases_from_testlink()


def _test_id(testcase: dict) -> str:
    return _safe_filename(testcase.get("name", f"{{PROJECT_NAME}}_case"))


def _write_execution_log(testcase: dict, status: str, notes: str) -> str:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{{datetime.now().strftime('%Y%m%d_%H%M%S')}}_{{_safe_filename(testcase.get('name', 'testcase'))}}.log"
    path = LOG_DIR / filename
    path.write_text(
        "\\n".join(
            [
                f"project={{PROJECT_NAME}}",
                f"testcase={{testcase.get('name', '')}}",
                f"status={{status}}",
                f"target_url={{testcase.get('testdata', {{}}).get('target_url', '')}}",
                f"notes={{notes}}",
            ]
        )
        + "\\n",
        encoding="utf-8",
    )
    return str(path)


def _normalize_text(value: str) -> str:
    return re.sub(r"\\s+", "", str(value or "")).lower()


def _resolve_value(raw_value, testdata: dict) -> str:
    if raw_value is None:
        return ""
    value = str(raw_value)
    if value in testdata:
        return str(testdata[value])
    for key, replacement in testdata.items():
        if isinstance(replacement, (str, int, float)):
            value = value.replace("${{" + key + "}}", str(replacement))
            value = value.replace("{{" + key + "}}", str(replacement))
    return value


def _resolve_selector(raw_selector: str, testdata: dict) -> str:
    aliases = testdata.get("selectors", {{}})
    if not isinstance(aliases, dict):
        aliases = {{}}
    return resolve_selector(str(raw_selector or ""), aliases)


def _locator(page: Page, selector: str, testdata: dict):
    selector = _resolve_selector(selector, testdata)
    if not selector:
        raise ValueError("Playwright action is missing a selector.")
    return page.locator(selector)


def _run_api_steps(steps, testdata: dict) -> None:
    if not steps:
        return
    if not isinstance(steps, list):
        raise ValueError("API setup/teardown must be a list.")
    for step in steps:
        if not isinstance(step, dict):
            continue
        url = _resolve_value(step.get("url", ""), testdata)
        if not url:
            continue
        method = str(step.get("method", "GET")).upper()
        headers = {{"Content-Type": "application/json", **dict(step.get("headers", {{}}) or {{}})}}
        body = step.get("json")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        http_request = request.Request(url, data=data, headers=headers, method=method)
        with request.urlopen(http_request, timeout=30) as response:
            response_text = response.read().decode("utf-8").strip()
        save_as = step.get("save_as")
        if save_as and response_text:
            try:
                testdata[str(save_as)] = json.loads(response_text)
            except json.JSONDecodeError:
                testdata[str(save_as)] = response_text


def _wait_for_page_ready(page: Page) -> None:
    page.wait_for_timeout(500)
    try:
        loading = page.locator("text=/Loading/i")
        if loading.count() > 0:
            loading.first.wait_for(state="hidden", timeout=15000)
    except Exception:
        pass


def _execute_action(page: Page, action_config: dict, testdata: dict) -> None:
    selector = action_config.get("selector") or action_config.get("locator")
    action = str(action_config.get("action", "")).strip().lower()
    value = _resolve_value(
        action_config.get("value")
        or action_config.get("text")
        or action_config.get("expected")
        or action_config.get("expected_from_testdata"),
        testdata,
    )

    if action in {{"fill", "type"}}:
        target = _locator(page, selector, testdata).first
        target.wait_for(state="visible", timeout=15000)
        target.fill(value)
        return

    if action == "click":
        target = _locator(page, selector, testdata).first
        target.wait_for(state="visible", timeout=15000)
        target.click()
        page.wait_for_timeout(300)
        return

    if action == "click_accept_dialog":
        dialog_text = value
        target = _locator(page, selector, testdata).first
        target.wait_for(state="visible", timeout=15000)

        def _accept_dialog(dialog):
            dialog.accept(dialog_text)

        page.once("dialog", _accept_dialog)
        target.click()
        page.wait_for_timeout(500)
        return

    if action == "select":
        target = _locator(page, selector, testdata).first
        target.wait_for(state="attached", timeout=15000)
        target.select_option(value)
        page.wait_for_timeout(200)
        return

    if action == "check":
        _locator(page, selector, testdata).first.check()
        return

    if action == "uncheck":
        _locator(page, selector, testdata).first.uncheck()
        return

    if action == "assert_visible":
        _locator(page, selector, testdata).first.wait_for(state="visible", timeout=15000)
        return

    if action == "assert_text":
        actual = _normalize_text(_locator(page, selector, testdata).first.inner_text())
        expected = _normalize_text(value)
        assert expected in actual
        return

    if action == "assert_url":
        page.wait_for_url(f"**{value}**", timeout=15000)
        assert value in page.url
        return

    raise ValueError(f"Unsupported Playwright action: {{action}}")


def _execute_assertions(page: Page, testdata: dict) -> bool:
    _wait_for_page_ready(page)
    assertions = testdata.get("assertions", [])
    for assertion in assertions:
        if not isinstance(assertion, dict):
            continue
        selector = assertion.get("selector") or "body"
        assertion_type = str(assertion.get("assertion_type", "text")).lower()
        expected = _resolve_value(assertion.get("expected", ""), testdata)

        if assertion_type == "visible":
            should_be_visible = str(expected).lower() not in {{"false", "0", "no"}}
            locator = _locator(page, selector, testdata).first
            if should_be_visible:
                locator.wait_for(state="visible", timeout=15000)
            else:
                assert _locator(page, selector, testdata).count() == 0 or not locator.is_visible()
        elif assertion_type == "url":
            assert expected in page.url
        elif assertion_type == "value":
            actual = _normalize_text(_locator(page, selector, testdata).first.input_value())
            assert actual == _normalize_text(expected)
        else:
            actual = _normalize_text(_locator(page, selector, testdata).first.inner_text())
            assert _normalize_text(expected) in actual
    return bool(assertions)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        headless = os.getenv("PLAYWRIGHT_HEADLESS", "false").lower() not in ("false", "0", "no")
        browser_instance = playwright.chromium.launch(headless=headless, slow_mo=250)
        yield browser_instance
        browser_instance.close()


@pytest.mark.parametrize("testcase", _load_runtime_testcases(), ids=_test_id)
def test_generated_application_case(browser, testcase):
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    context = browser.new_context(record_video_dir=str(VIDEO_DIR))
    page = context.new_page()
    screenshot_path = ""
    video_path = ""
    status = "p"
    notes = f"{{PROJECT_NAME}} Playwright test passed."
    error_message = ""
    stack_trace = ""
    current_url = ""

    try:
        testdata = testcase.get("testdata", {{}})
        _run_api_steps(testdata.get("setup_api", []), testdata)
        target_url = testdata.get("target_url") or DEFAULT_TARGET_URL
        if not target_url:
            raise ValueError(f"Testcase '{{testcase.get('name', '')}}' has no target_url.")

        page.goto(target_url, wait_until="domcontentloaded")
        current_url = page.url
        _wait_for_page_ready(page)

        actions = testdata.get("actions", [])
        if not actions:
            raise ValueError(f"Testcase '{{testcase.get('name', '')}}' has no executable actions.")
        for action_config in actions:
            if isinstance(action_config, dict):
                _execute_action(page, action_config, testdata)
                current_url = page.url

        if not _execute_assertions(page, testdata):
            raise ValueError(f"Testcase '{{testcase.get('name', '')}}' has no executable assertions.")
    except Exception as exc:
        status = "f"
        notes = f"{{PROJECT_NAME}} Playwright test failed: {{type(exc).__name__}}: {{exc}}"
        error_message = notes
        stack_trace = traceback.format_exc()
        current_url = page.url
        screenshot_path = str(
            SCREENSHOT_DIR
            / f"{{datetime.now().strftime('%Y%m%d_%H%M%S')}}_{{_safe_filename(testcase.get('name', 'generated_case'))}}.png"
        )
        try:
            page.screenshot(path=screenshot_path, full_page=True)
        except Exception as screenshot_exc:
            notes += f" | Screenshot failed: {{screenshot_exc}}"
            screenshot_path = ""
        raise
    finally:
        video = page.video
        try:
            _run_api_steps(testcase.get("testdata", {{}}).get("teardown_api", []), testcase.get("testdata", {{}}))
        except Exception as teardown_exc:
            notes += f" | Teardown failed: {{teardown_exc}}"
        page.close()
        context.close()
        if video and status == "f":
            try:
                video_path = video.path()
            except Exception:
                video_path = ""
        elif video:
            try:
                pass_video_path = Path(video.path())
                if pass_video_path.exists():
                    pass_video_path.unlink()
            except Exception:
                pass

        log_path = _write_execution_log(testcase, status, notes)
        upload_execution_result(
            testcase=testcase,
            status=status,
            notes=notes,
            screenshot_path=screenshot_path,
            log_path=log_path,
            video_path=video_path,
        )
        sync_issue_for_test_result(
            testcase=testcase,
            status=status,
            notes=error_message or notes,
            screenshot_path=screenshot_path,
            log_path=log_path,
            video_path=video_path,
            stack_trace=stack_trace,
            current_url=current_url,
        )
'''


def _remove_old_generated_scripts(target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    for path in target_path.parent.glob("test_*_generated.py"):
        if path.resolve() == target_path.resolve():
            continue
        path.unlink()


def generate_playwright_tests() -> Path:
    testcases = load_testcases_from_testlink()
    try:
        write_selector_validation_report(testcases)
    except Exception as exc:
        print(f"[ERROR] Selector validation skipped because TestLink data could not be loaded: {exc}")
    _remove_old_generated_scripts(GENERATED_TEST_PATH)
    GENERATED_TEST_PATH.write_text(_build_generic_test_code(), encoding="utf-8")
    log_success(
        f"Generated generic Playwright pytest script for {config.REPO_NAME}: "
        f"{GENERATED_TEST_PATH}."
    )
    return GENERATED_TEST_PATH
