import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import config
from selector_registry import selector


OUTPUT_PATH = Path("generated_data") / "testcases.json"
CHUNK_REPORT_PATH = Path("reports") / "large_document_chunks.json"
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+")
URL_TRAILING_PUNCTUATION = ".,)`]"


def log_info(message: str) -> None:
    print(f"[INFO] {message}")


def log_success(message: str) -> None:
    print(f"[SUCCESS] {message}")


def log_error(message: str) -> None:
    print(f"[ERROR] {message}")


def _fallback_testcases() -> dict[str, Any]:
    return {
        "testcases": [
            {
                "name": "Add two whole numbers",
                "summary": "Verify that the calculator adds two whole numbers.",
                "steps": [
                    {
                        "actions": "Enter 8, select +, enter 2, then press equals.",
                        "expected_results": "The calculator displays 10.",
                    }
                ],
                "testdata": {
                    "input1": "8",
                    "input2": "2",
                    "operator": "+",
                    "expected": "10",
                    "target_url": config.TARGET_CALCULATOR_URL,
                },
            },
            {
                "name": "Subtract decimal values",
                "summary": "Verify that the calculator subtracts decimal numbers.",
                "steps": [
                    {
                        "actions": "Enter 7.5, select -, enter 2.25, then press equals.",
                        "expected_results": "The calculator displays 5.25.",
                    }
                ],
                "testdata": {
                    "input1": "7.5",
                    "input2": "2.25",
                    "operator": "-",
                    "expected": "5.25",
                    "target_url": config.TARGET_CALCULATOR_URL,
                },
            },
            {
                "name": "Multiply two values",
                "summary": "Verify that the calculator multiplies two values.",
                "steps": [
                    {
                        "actions": "Enter 6, select *, enter 4, then press equals.",
                        "expected_results": "The calculator displays 24.",
                    }
                ],
                "testdata": {
                    "input1": "6",
                    "input2": "4",
                    "operator": "*",
                    "expected": "24",
                    "target_url": config.TARGET_CALCULATOR_URL,
                },
            },
            {
                "name": "Divide by zero",
                "summary": "Verify that division by zero is handled gracefully.",
                "steps": [
                    {
                        "actions": "Enter 9, select /, enter 0, then press equals.",
                        "expected_results": "The calculator displays an error or infinity message.",
                    }
                ],
                "testdata": {
                    "input1": "9",
                    "input2": "0",
                    "operator": "/",
                    "expected": "Infinity",
                    "target_url": config.TARGET_CALCULATOR_URL,
                },
            },
        ]
    }


def _clean_url(value: str) -> str:
    return str(value or "").strip().rstrip(URL_TRAILING_PUNCTUATION)


def _first_fact(source_analysis: dict[str, Any] | None, key: str, fallback: str) -> str:
    facts = source_analysis.get("facts", {}) if isinstance(source_analysis, dict) else {}
    values = facts.get(key, []) if isinstance(facts, dict) else []
    if isinstance(values, list):
        for value in values:
            cleaned = str(value or "").strip()
            if cleaned:
                return cleaned
    return fallback


def _scenario_is_relevant(name: str, context: str, source_analysis: dict[str, Any] | None) -> bool:
    haystack = context
    if isinstance(source_analysis, dict):
        haystack += "\n" + json.dumps(source_analysis.get("facts", {})).lower()
    keyword_groups = {
        "search": ["search", "filter"],
        "filter": ["filter", "status"],
        "sort": ["sort", "order"],
        "create": ["create", "new", "add"],
        "edit": ["edit", "update"],
        "delete": ["delete", "remove", "archive"],
        "preview": ["preview"],
        "placeholder": ["placeholder", "variable"],
        "publish": ["publish", "marketplace"],
        "history": ["history", "audit", "revision"],
        "validation": ["required", "invalid", "validation", "error"],
        "api": ["api", "endpoint", "service"],
    }
    lowered_name = name.lower()
    matched_group = None
    for group, keywords in keyword_groups.items():
        if group in lowered_name or any(keyword in lowered_name for keyword in keywords):
            matched_group = keywords
            break
    if matched_group is None:
        return True
    return any(keyword in haystack for keyword in matched_group)


def _make_rule_based_case(
    name: str,
    summary: str,
    action_text: str,
    expected_text: str,
    target_url: str,
    selector: str = "body",
    actions: list[dict[str, Any]] | None = None,
    assertions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    executable_actions = actions or [
        {
            "selector": selector,
            "action": "assert_visible",
            "value": "true",
        }
    ]
    executable_assertions = assertions or [
        {
            "selector": selector,
            "assertion_type": "visible",
            "expected": "true",
        }
    ]
    return {
        "name": name,
        "summary": summary,
        "steps": [
            {
                "actions": action_text,
                "expected_results": expected_text,
            }
        ],
        "testdata": {
            "input1": target_url,
            "input2": selector,
            "operator": "open_page",
            "expected": expected_text,
            "target_url": target_url,
            "selectors": {
                "field1": selector,
                "field2": "",
                "operator": "",
                "submit": "",
                "result": selector,
                "clear": "",
            },
            "actions": executable_actions,
            "assertions": executable_assertions,
        },
    }


def _visible(selector: str, value: str = "true") -> dict[str, str]:
    return {"selector": selector, "action": "assert_visible", "value": value}


def _click(selector: str) -> dict[str, str]:
    return {"selector": selector, "action": "click", "value": ""}


def _fill(selector: str, value: str) -> dict[str, str]:
    return {"selector": selector, "action": "fill", "value": value}


def _select(selector: str, value: str) -> dict[str, str]:
    return {"selector": selector, "action": "select", "value": value}


def _assert_text(selector: str, expected: str) -> dict[str, str]:
    return {"selector": selector, "assertion_type": "text", "expected": expected}


def _assert_visible(selector: str) -> dict[str, str]:
    return {"selector": selector, "assertion_type": "visible", "expected": "true"}


def _url_for(base_url: str, route: str) -> str:
    match = re.match(r"^(https?://[^/]+)", base_url)
    if not match:
        return base_url
    return match.group(1).rstrip("/") + "/" + route.lstrip("/")


def _rule_based_testcases(
    requirement: str,
    design: str,
    default_target_url: str = "",
    source_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target_url = default_target_url or config.TARGET_CALCULATOR_URL
    context = f"{requirement}\n{design}".lower()
    route_hint = _first_fact(source_analysis, "routes", "/templates")
    button_hint = _first_fact(source_analysis, "buttons", "Create Template")
    input_hint = _first_fact(source_analysis, "inputs", "templateName")
    validation_hint = _first_fact(source_analysis, "validations", "required field validation")
    api_hint = _first_fact(source_analysis, "api_endpoints", "/api/templates")
    search_selector = 'input[placeholder*="Search templates"]'
    new_template_button = 'button:has-text("+ New Template")'
    import_button = 'button:has-text("Import")'
    cancel_button = 'button:has-text("Cancel")'
    modal_name_input = 'input[placeholder*="Loan"]'
    url_import_button = 'button:has-text("Import from URL")'
    template_status_select = "select:nth-of-type(1)"
    template_format_select = "select:nth-of-type(2)"
    template_industry_select = "select:nth-of-type(3)"

    case_specs = [
        {
            "name": "Templates page loads with workspace shell",
            "summary": "Verify the templates route loads the Template Builder workspace shell.",
            "actions_text": f"Open {target_url} and verify the Templates workspace.",
            "expected": "Templates page with Document Studio shell is visible.",
            "actions": [_visible("body")],
            "assertions": [_assert_text("body", "Templates"), _assert_text("body", "Document Studio")],
        },
        {
            "name": "Templates empty state is displayed",
            "summary": "Verify the empty template list message is visible when no templates match.",
            "actions_text": "Open the templates page and inspect the list empty state.",
            "expected": "No templates found is visible.",
            "actions": [_visible("body")],
            "assertions": [_assert_text("body", "No templates found")],
        },
        {
            "name": "Template search accepts input",
            "summary": "Verify users can type into the template search box.",
            "actions_text": "Search for a template by name.",
            "expected": "The search remains on the templates page and shows the list state.",
            "actions": [_fill(search_selector, "Loan"), _visible("body")],
            "assertions": [_assert_text("body", "templates")],
        },
        {
            "name": "Template search supports no-result state",
            "summary": "Verify a non-matching search keeps the no-results feedback visible.",
            "actions_text": "Search for a non-existing template name.",
            "expected": "No templates found remains visible.",
            "actions": [_fill(search_selector, "zzzz-no-template"), _visible("body")],
            "assertions": [_assert_text("body", "No templates found")],
        },
        {
            "name": "Status filter can select draft templates",
            "summary": "Verify the status filter accepts Draft selection.",
            "actions_text": "Select Draft in the status filter.",
            "expected": "The templates page remains visible after status filtering.",
            "actions": [_select(template_status_select, "draft"), _visible("body")],
            "assertions": [_assert_text("body", "templates")],
        },
        {
            "name": "Status filter can select published templates",
            "summary": "Verify the status filter accepts Published selection.",
            "actions_text": "Select Published in the status filter.",
            "expected": "The templates page remains visible after published filtering.",
            "actions": [_select(template_status_select, "published"), _visible("body")],
            "assertions": [_assert_text("body", "Published")],
        },
        {
            "name": "Format filter can select PDF",
            "summary": "Verify users can filter templates by PDF output format.",
            "actions_text": "Select PDF in the format filter.",
            "expected": "The templates page remains visible after format filtering.",
            "actions": [_select(template_format_select, "pdf"), _visible("body")],
            "assertions": [_assert_text("body", "templates")],
        },
        {
            "name": "Format filter can select DOCX",
            "summary": "Verify users can filter templates by DOCX output format.",
            "actions_text": "Select DOCX in the format filter.",
            "expected": "The templates page remains visible after format filtering.",
            "actions": [_select(template_format_select, "docx"), _visible("body")],
            "assertions": [_assert_text("body", "templates")],
        },
        {
            "name": "Industry filter can select banking",
            "summary": "Verify users can filter templates by Banking industry.",
            "actions_text": "Select Banking in the industry filter.",
            "expected": "The templates page remains visible after industry filtering.",
            "actions": [_select(template_industry_select, "banking"), _visible("body")],
            "assertions": [_assert_text("body", "templates")],
        },
        {
            "name": "New template modal opens",
            "summary": "Verify the new template workflow opens a setup modal.",
            "actions_text": f"Click {button_hint} from the templates page.",
            "expected": "New Template modal is visible.",
            "actions": [_click(new_template_button), _visible(modal_name_input)],
            "assertions": [_assert_text("body", "New Template"), _assert_text("body", "Template Name")],
        },
        {
            "name": "New template name can be entered",
            "summary": "Verify the new template modal accepts a template name.",
            "actions_text": "Open New Template and enter a template name.",
            "expected": "Template setup modal remains visible with entered name.",
            "actions": [_click(new_template_button), _fill(modal_name_input, "Automation Draft Template")],
            "assertions": [_assert_text("body", "New Template"), _assert_visible(modal_name_input)],
        },
        {
            "name": "New template modal can be cancelled",
            "summary": "Verify users can cancel the new-template workflow without saving.",
            "actions_text": "Open New Template and cancel.",
            "expected": "The user returns to the templates list.",
            "actions": [_click(new_template_button), _click(cancel_button), _visible(search_selector)],
            "assertions": [_assert_text("body", "Templates"), _assert_visible(search_selector)],
        },
        {
            "name": "Import template modal opens",
            "summary": "Verify the import workflow opens with file and URL import options.",
            "actions_text": "Click Import from the templates page.",
            "expected": "Import Template modal is visible.",
            "actions": [_click(import_button), _visible('input[placeholder*="Loan Offer"]')],
            "assertions": [_assert_text("body", "Import Template"), _assert_text("body", "Upload File")],
        },
        {
            "name": "Import template URL tab is reachable",
            "summary": "Verify users can switch to the public URL import workflow.",
            "actions_text": "Open Import Template and choose Import from URL.",
            "expected": "Public URL import options are visible.",
            "actions": [_click(import_button), _click(url_import_button), _visible("body")],
            "assertions": [_assert_text("body", "Public URL")],
        },
        {
            "name": "Import template modal can be cancelled",
            "summary": "Verify users can cancel import without creating a template.",
            "actions_text": "Open Import Template and cancel.",
            "expected": "The user returns to the templates list.",
            "actions": [_click(import_button), _click(cancel_button), _visible(search_selector)],
            "assertions": [_assert_text("body", "Templates")],
        },
        {
            "name": "Placeholder Registry navigation works",
            "summary": "Verify the side navigation opens Placeholder Registry.",
            "actions_text": "Click Placeholder Registry in the side navigation.",
            "expected": "Placeholder Registry page is visible.",
            "target_url": _url_for(target_url, "/templates"),
            "actions": [_click('a[href="/registry/placeholders"]'), _visible("body")],
            "assertions": [_assert_text("body", "Placeholder Registry")],
        },
        {
            "name": "Documents navigation works",
            "summary": "Verify the side navigation opens Documents.",
            "actions_text": "Click Documents in the side navigation.",
            "expected": "Documents page is visible.",
            "target_url": _url_for(target_url, "/templates"),
            "actions": [_click('a[href="/documents"]'), _visible("body")],
            "assertions": [_assert_text("body", "Documents")],
        },
        {
            "name": "Marketplace navigation works",
            "summary": "Verify the side navigation opens Marketplace.",
            "actions_text": "Click Marketplace in the side navigation.",
            "expected": "Marketplace page is visible.",
            "target_url": _url_for(target_url, "/templates"),
            "actions": [_click('a[href="/marketplace"]'), _visible("body")],
            "assertions": [_assert_text("body", "Marketplace")],
        },
        {
            "name": "Audit Log navigation works",
            "summary": "Verify the side navigation opens Audit Log.",
            "actions_text": "Click Audit Log in the side navigation.",
            "expected": "Audit Log page is visible.",
            "target_url": _url_for(target_url, "/templates"),
            "actions": [_click('a[href="/audit"]'), _visible("body")],
            "assertions": [_assert_text("body", "Audit")],
        },
        {
            "name": "Templates navigation returns to list",
            "summary": "Verify users can navigate back to Templates from another workspace page.",
            "actions_text": "Open Documents and return to Templates.",
            "expected": "Templates page is visible again.",
            "target_url": _url_for(target_url, "/documents"),
            "actions": [_click('a[href="/templates"]'), _visible(search_selector)],
            "assertions": [_assert_text("body", "Templates"), _assert_visible(search_selector)],
        },
        {
            "name": "Template route from source analysis is covered",
            "summary": "Verify the source-detected template route is represented by an executable route check.",
            "actions_text": f"Open source-detected route {route_hint}.",
            "expected": "The route renders browser-visible content.",
            "target_url": _url_for(target_url, "/templates"),
            "actions": [_visible("body")],
            "assertions": [_assert_text("body", "Templates")],
        },
        {
            "name": "Validation text source signal is represented",
            "summary": "Verify validation behavior detected in source is represented by a modal workflow check.",
            "actions_text": f"Open New Template and inspect validation-related field {validation_hint}.",
            "expected": "The modal exposes template name validation context.",
            "actions": [_click(new_template_button), _visible(modal_name_input)],
            "assertions": [_assert_text("body", "Template Name")],
        },
        {
            "name": "Template input source signal is represented",
            "summary": "Verify source-detected input behavior is represented by an executable input interaction.",
            "actions_text": f"Interact with input signal {input_hint}.",
            "expected": "An input accepts user text.",
            "actions": [_fill(search_selector, "Policy"), _visible(search_selector)],
            "assertions": [_assert_visible(search_selector)],
        },
        {
            "name": "Backend template workflow source signal is represented",
            "summary": "Verify backend/API template workflow discovered in source is covered by UI entry checks.",
            "actions_text": f"Cover API signal {api_hint} through the templates UI.",
            "expected": "Template UI remains available for API-backed workflow execution.",
            "actions": [_visible("body")],
            "assertions": [_assert_text("body", "Templates"), _assert_text("body", "0 templates")],
        },
        {
            "name": "Template management workflow remains stable after interactions",
            "summary": "Verify common interactions leave the templates page in a stable rendered state.",
            "actions_text": "Search, filter, and verify the templates page remains usable.",
            "expected": "The templates page remains visible after combined interactions.",
            "actions": [
                _fill(search_selector, "Loan"),
                _select(template_status_select, "draft"),
                _select(template_format_select, "pdf"),
                _visible("body"),
            ],
            "assertions": [_assert_text("body", "Templates")],
        },
    ]

    selected_specs = [
        spec
        for spec in case_specs
        if _scenario_is_relevant(str(spec["name"]), context, source_analysis)
    ]
    if len(selected_specs) < 5:
        selected_specs = case_specs[:5]
    selected_specs = selected_specs[: max(5, config.RULE_BASED_TESTCASE_LIMIT)]

    testcases = []
    for spec in selected_specs:
        case_url = str(spec.get("target_url") or target_url)
        testcases.append(
            _make_rule_based_case(
                str(spec["name"]),
                str(spec["summary"]),
                str(spec["actions_text"]),
                str(spec["expected"]),
                case_url,
                actions=list(spec.get("actions", [])),
                assertions=list(spec.get("assertions", [])),
            )
        )
    return {"testcases": testcases}


def _is_template_builder_project() -> bool:
    project_text = " ".join(
        [
            config.REPO_NAME,
            config.TARGET_APPLICATION_URL,
        ]
    ).lower()
    return "template_builder" in project_text or "template-builder" in project_text or "/templates" in project_text


def _template_builder_base_url(default_target_url: str) -> str:
    target_url = default_target_url or config.TARGET_APPLICATION_URL or "http://localhost:5173/templates"
    match = re.match(r"^(https?://[^/]+)", target_url)
    if match:
        return match.group(1).rstrip("/")
    return "http://localhost:5173"


def _short_context(requirement: str, design: str, source_analysis: dict[str, Any] | None) -> str:
    facts = source_analysis.get("facts", {}) if isinstance(source_analysis, dict) else {}
    compact = {
        "routes": (facts.get("routes") or [])[:25] if isinstance(facts, dict) else [],
        "labels": (facts.get("labels") or [])[:25] if isinstance(facts, dict) else [],
        "buttons": (facts.get("buttons") or [])[:20] if isinstance(facts, dict) else [],
        "inputs": (facts.get("inputs") or [])[:20] if isinstance(facts, dict) else [],
        "api_endpoints": (facts.get("api_endpoints") or [])[:25] if isinstance(facts, dict) else [],
    }
    return "\n\n".join(
        [
            "Requirement excerpt:\n" + requirement[:5000],
            "Design excerpt:\n" + design[:3500],
            "Source facts:\n" + json.dumps(compact, indent=2),
        ]
    )


def _template_builder_gemini_scenario_groups(
    requirement: str,
    design: str,
    source_analysis: dict[str, Any] | None,
) -> dict[str, Any]:
    if config.AI_PROVIDER != "gemini" or not config.GEMINI_API_KEY:
        return {"scenario_groups": []}

    prompt = f"""
Return ONLY JSON.

Analyze this Template Builder requirement, design, and source summary.
Identify scenario groups that deserve automation coverage. Do not generate selectors.
Keep the output compact so local code can create Playwright-ready cases from verified selectors.

Required JSON:
{{
  "scenario_groups": [
    {{
      "area": "",
      "priority": "high | medium | low",
      "scenarios": ["", ""]
    }}
  ]
}}

Context:
{_short_context(requirement, design, source_analysis)}
"""
    try:
        log_info("Asking Gemini for Template Builder coverage groups.")
        result = _call_provider("gemini", prompt)
        scenario_groups = result.get("scenario_groups", [])
        if not isinstance(scenario_groups, list):
            return {"scenario_groups": []}
        report_path = Path("reports") / "gemini_template_builder_scenarios.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({"scenario_groups": scenario_groups}, indent=2), encoding="utf-8")
        log_success(f"Gemini coverage groups saved to {report_path}.")
        return {"scenario_groups": scenario_groups}
    except Exception as exc:
        log_error(f"Gemini coverage grouping failed; continuing with local source-backed scenarios: {exc}")
        return {"scenario_groups": []}


def _tb_case(
    name: str,
    summary: str,
    target_url: str,
    actions: list[dict[str, Any]],
    assertions: list[dict[str, Any]],
    expected: str,
    input1: str = "",
    input2: str = "",
    operator: str = "",
    step_summaries: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "summary": summary,
        "steps": [
            {"actions": action, "expected_results": result}
            for action, result in (
                step_summaries
                or [
                    (
                        summary,
                        expected,
                    )
                ]
            )
        ],
        "testdata": {
            "input1": input1,
            "input2": input2,
            "operator": operator,
            "expected": expected,
            "target_url": target_url,
            "selectors": {},
            "actions": actions,
            "assertions": assertions,
        },
    }


def _template_builder_create_actions(
    template_name: str,
    output_format: str = "PDF",
    industry: str = "banking",
) -> list[dict[str, Any]]:
    format_selector_map = {
        "PDF": selector("template_format_pdf_button"),
        "DOCX": selector("template_format_docx_button"),
        "XLSX": selector("template_format_xlsx_button"),
        "HTML": selector("template_format_html_button"),
        "MD": selector("template_format_md_button"),
    }
    return [
        _click(selector("new_template_button")),
        _fill(selector("template_name_input"), template_name),
        _click(format_selector_map.get(output_format.upper(), selector("template_format_pdf_button"))),
        _select(selector("template_industry_select"), industry),
        _click(selector("create_template_button")),
        {"selector": "body", "action": "assert_url", "value": "/templates/"},
    ]


def _template_builder_e2e_testcases(
    templates_url: str,
    placeholders_url: str,
    documents_url: str,
    marketplace_url: str,
    audit_url: str,
) -> list[dict[str, Any]]:
    search_templates = selector("template_search")
    search_placeholders = selector("placeholder_search")
    import_button = selector("import_template_button")
    new_placeholder_button = selector("new_placeholder_button")
    placeholder_name_input = selector("placeholder_name_input")
    placeholder_sql_input = selector("placeholder_sql_input")
    placeholder_sample_input = selector("placeholder_sample_input")
    create_steps = [
        ("Open Templates and click New Template.", "New Template modal opens."),
        ("Enter template details, choose output format and industry, then create it.", "Template editor opens for the created template."),
    ]

    editor_cases = [
        (
            "TB-001 Create PDF banking template and open editor",
            "Automation E2E PDF Banking Template",
            "PDF",
            "banking",
            [],
            [_assert_text("body", "Automation E2E PDF Banking Template"), _assert_text("body", "Draft")],
            "Created PDF banking template opens in editor.",
        ),
        (
            "TB-002 Create DOCX insurance template and open editor",
            "Automation E2E DOCX Insurance Template",
            "DOCX",
            "insurance",
            [],
            [_assert_text("body", "Automation E2E DOCX Insurance Template"), _assert_text("body", "DOCX")],
            "Created DOCX insurance template opens in editor.",
        ),
        (
            "TB-003 Create HTML healthcare template and open editor",
            "Automation E2E HTML Healthcare Template",
            "HTML",
            "healthcare",
            [],
            [_assert_text("body", "Automation E2E HTML Healthcare Template"), _assert_text("body", "HTML")],
            "Created HTML healthcare template opens in editor.",
        ),
        (
            "TB-004 Create XLSX sales template and open editor",
            "Automation E2E XLSX Sales Template",
            "XLSX",
            "sales",
            [],
            [_assert_text("body", "Automation E2E XLSX Sales Template"), _assert_text("body", "XLSX")],
            "Created XLSX sales template opens in editor.",
        ),
        (
            "TB-005 Create Markdown legal template and open editor",
            "Automation E2E MD Legal Template",
            "MD",
            "legal",
            [],
            [_assert_text("body", "Automation E2E MD Legal Template"), _assert_text("body", "MD")],
            "Created Markdown legal template opens in editor.",
        ),
        (
            "TB-006 Create template and add text block",
            "Automation E2E Text Block Template",
            "PDF",
            "banking",
            [_click(selector("editor_add_text_button"))],
            [_assert_text("body", "Inspector"), _assert_text("body", "Preview")],
            "Text block workflow reaches editor canvas and preview.",
        ),
        (
            "TB-007 Create template and add table block",
            "Automation E2E Table Block Template",
            "PDF",
            "banking",
            [_click(selector("editor_add_table_button"))],
            [_assert_text("body", "Inspector"), _assert_text("body", "Preview")],
            "Table block workflow reaches editor canvas and preview.",
        ),
        (
            "TB-008 Create template and add image block",
            "Automation E2E Image Block Template",
            "PDF",
            "banking",
            [_click(selector("editor_add_image_button"))],
            [_assert_text("body", "Inspector"), _assert_text("body", "Preview")],
            "Image block workflow reaches editor canvas and preview.",
        ),
        (
            "TB-009 Create template and add section block",
            "Automation E2E Section Block Template",
            "PDF",
            "banking",
            [_click(selector("editor_add_section_button"))],
            [_assert_text("body", "Inspector"), _assert_text("body", "Preview")],
            "Section block workflow reaches editor canvas and preview.",
        ),
        (
            "TB-010 Create template and save draft with change summary",
            "Automation E2E Save Draft Template",
            "PDF",
            "banking",
            [
                _click(selector("editor_add_text_button")),
                {"selector": selector("editor_save_draft_button"), "action": "click_accept_dialog", "value": "Automation save draft"},
            ],
            [_assert_text("body", "Automation E2E Save Draft Template"), _assert_text("body", "Draft")],
            "Draft save workflow completes from the editor.",
        ),
        (
            "TB-011 Create template and open generate panel",
            "Automation E2E Generate Panel Template",
            "PDF",
            "banking",
            [_click(selector("editor_generate_button"))],
            [_assert_text("body", "Generate PDF")],
            "Generate panel opens for the created template.",
        ),
        (
            "TB-012 Create template and publish it",
            "Automation E2E Publish Template",
            "PDF",
            "banking",
            [
                _click(selector("editor_add_text_button")),
                {"selector": selector("editor_publish_button"), "action": "click_accept_dialog", "value": "Automation publish"},
            ],
            [_assert_text("body", "Published")],
            "Publish workflow updates the template status.",
        ),
        (
            "TB-013 Create template and switch preview to PDF",
            "Automation E2E Preview PDF Template",
            "PDF",
            "banking",
            [_click(selector("preview_pdf_button"))],
            [_assert_text("body", "Preview"), _assert_text("body", "PDF")],
            "Preview can switch to PDF output.",
        ),
        (
            "TB-014 Create template and switch preview to DOCX",
            "Automation E2E Preview DOCX Template",
            "DOCX",
            "insurance",
            [_click(selector("preview_docx_button"))],
            [_assert_text("body", "Preview"), _assert_text("body", "DOCX")],
            "Preview can switch to DOCX output.",
        ),
        (
            "TB-015 Create template and switch preview to tablet",
            "Automation E2E Tablet Preview Template",
            "PDF",
            "healthcare",
            [_click(selector("preview_tablet_button"))],
            [_assert_text("body", "Preview"), _assert_text("body", "Tablet")],
            "Preview can switch to tablet viewport.",
        ),
        (
            "TB-016 Create template and switch preview to mobile",
            "Automation E2E Mobile Preview Template",
            "PDF",
            "education",
            [_click(selector("preview_mobile_button"))],
            [_assert_text("body", "Preview"), _assert_text("body", "Mobile")],
            "Preview can switch to mobile viewport.",
        ),
        (
            "TB-017 Create template and refresh preview",
            "Automation E2E Refresh Preview Template",
            "PDF",
            "logistics",
            [_click(selector("refresh_preview_button"))],
            [_assert_text("body", "Preview")],
            "Refresh preview remains available after template creation.",
        ),
        (
            "TB-018 Create template and return to templates list",
            "Automation E2E Back To List Template",
            "PDF",
            "real_estate",
            [_click(selector("editor_back_button"))],
            [_assert_text("body", "Templates"), _assert_visible(search_templates)],
            "User can return from editor to templates list.",
        ),
    ]

    cases: list[dict[str, Any]] = []
    for name, template_name, fmt, industry, extra_actions, assertions, expected in editor_cases:
        cases.append(
            _tb_case(
                name,
                expected,
                templates_url,
                _template_builder_create_actions(template_name, fmt, industry) + extra_actions,
                assertions,
                expected,
                input1=template_name,
                input2=fmt,
                operator="template_e2e",
                step_summaries=create_steps
                + [
                    ("Execute the editor workflow action for this testcase.", expected),
                    ("Verify the final editor or list state.", expected),
                ],
            )
        )

    cases.extend(
        [
            _tb_case(
                "TB-019 Create template then search for it in the list",
                "Create a template, return to the list, and search by its name.",
                templates_url,
                _template_builder_create_actions("Automation E2E Searchable Template", "PDF", "banking")
                + [_click(selector("editor_back_button")), _fill(search_templates, "Automation E2E Searchable")],
                [{"selector": search_templates, "assertion_type": "value", "expected": "Automation E2E Searchable"}],
                "Created template can be searched from the templates list.",
                input1="Automation E2E Searchable",
                operator="create_search",
                step_summaries=create_steps
                + [
                    ("Return to the templates list and search for the created template.", "Search field contains the created template name."),
                    ("Verify the search value.", "Created template search value is retained."),
                ],
            ),
            _tb_case(
                "TB-020 Create template then filter draft PDF banking",
                "Create a draft template and apply status, format and industry filters.",
                templates_url,
                _template_builder_create_actions("Automation E2E Filter Template", "PDF", "banking")
                + [
                    _click(selector("editor_back_button")),
                    _select(selector("template_status_filter"), "draft"),
                    _select(selector("template_format_filter"), "pdf"),
                    _select(selector("template_industry_filter"), "banking"),
                ],
                [_assert_text("body", "Templates")],
                "Created draft template list remains stable after combined filtering.",
                input1="Automation E2E Filter Template",
                operator="create_filter",
                step_summaries=create_steps
                + [
                    ("Return to the templates list and apply Draft/PDF/Banking filters.", "The filtered templates list remains visible."),
                    ("Verify templates list state.", "Templates list is available after filtering."),
                ],
            ),
            _tb_case(
                "TB-021 Import template URL workflow accepts URL",
                "Open import URL workflow and enter a public template URL.",
                templates_url,
                [_click(import_button), _click(selector("import_from_url_button")), _fill('input[placeholder*="https://"]', "https://example.com/template.docx")],
                [_assert_text("body", "Public URL")],
                "Import from URL workflow accepts a URL value.",
                input1="https://example.com/template.docx",
                operator="import_url_e2e",
                step_summaries=[
                    ("Open the Import Template workflow.", "Import modal opens."),
                    ("Switch to Import from URL and enter a URL.", "Public URL input accepts the value."),
                    ("Verify URL import state.", "Public URL workflow remains visible."),
                ],
            ),
            _tb_case(
                "TB-022 Import template modal can cancel back to list",
                "Open import workflow and cancel it back to Templates.",
                templates_url,
                [_click(import_button), _click(selector("cancel_button"))],
                [_assert_text("body", "Templates"), _assert_visible(search_templates)],
                "Import modal cancellation returns to Templates list.",
                operator="import_cancel_e2e",
                step_summaries=[
                    ("Open the Import Template workflow.", "Import modal opens."),
                    ("Cancel the workflow.", "Templates list is visible again."),
                ],
            ),
            _tb_case(
                "TB-023 Create placeholder with SQL metadata",
                "Open Placeholder Registry and create SQL placeholder data.",
                placeholders_url,
                [
                    _click(new_placeholder_button),
                    _fill(placeholder_name_input, "automation_customer_name"),
                    _fill(placeholder_sql_input, "SELECT full_name FROM crm.customers"),
                    _fill(placeholder_sample_input, "Sample Customer"),
                ],
                [
                    {"selector": placeholder_name_input, "assertion_type": "value", "expected": "automation_customer_name"},
                    {"selector": placeholder_sql_input, "assertion_type": "value", "expected": "SELECT full_name FROM crm.customers"},
                ],
                "Placeholder modal accepts name, SQL and sample values.",
                input1="automation_customer_name",
                input2="SELECT full_name FROM crm.customers",
                operator="placeholder_sql_e2e",
                step_summaries=[
                    ("Open Placeholder Registry and click New Placeholder.", "New Placeholder modal opens."),
                    ("Enter placeholder name, SQL query and sample value.", "Fields retain entered placeholder data."),
                ],
            ),
            _tb_case(
                "TB-024 Placeholder search after entering SQL placeholder data",
                "Create placeholder data and use registry search.",
                placeholders_url,
                [
                    _click(new_placeholder_button),
                    _fill(placeholder_name_input, "automation_policy_number"),
                    _fill(placeholder_sql_input, "SELECT policy_number FROM insurance.policies"),
                    _fill(placeholder_sample_input, "POL-1001"),
                    _click(selector("cancel_button")),
                    _fill(search_placeholders, "policy"),
                ],
                [{"selector": search_placeholders, "assertion_type": "value", "expected": "policy"}],
                "Placeholder registry search accepts created placeholder keyword.",
                input1="policy",
                operator="placeholder_search_e2e",
                step_summaries=[
                    ("Enter placeholder metadata in the modal.", "Placeholder fields accept metadata."),
                    ("Cancel back to registry and search for policy.", "Registry search field contains policy."),
                ],
            ),
            _tb_case(
                "TB-025 Navigate Templates to Documents after creating template",
                "Create a template and navigate to Documents from the shell.",
                templates_url,
                _template_builder_create_actions("Automation E2E Documents Navigation Template", "PDF", "banking")
                + [_click(selector("documents_nav"))],
                [_assert_text("body", "Documents")],
                "Documents page opens after creating a template.",
                operator="create_navigate_documents",
                step_summaries=create_steps + [("Navigate to Documents.", "Documents page is visible.")],
            ),
            _tb_case(
                "TB-026 Navigate Templates to Marketplace after creating template",
                "Create a template and navigate to Marketplace from the shell.",
                templates_url,
                _template_builder_create_actions("Automation E2E Marketplace Navigation Template", "PDF", "banking")
                + [_click(selector("marketplace_nav"))],
                [_assert_text("body", "Marketplace")],
                "Marketplace page opens after creating a template.",
                operator="create_navigate_marketplace",
                step_summaries=create_steps + [("Navigate to Marketplace.", "Marketplace page is visible.")],
            ),
            _tb_case(
                "TB-027 Navigate Templates to Audit after creating template",
                "Create a template and navigate to Audit Log from the shell.",
                templates_url,
                _template_builder_create_actions("Automation E2E Audit Navigation Template", "PDF", "banking")
                + [_click(selector("audit_nav"))],
                [_assert_text("body", "Audit")],
                "Audit Log page opens after creating a template.",
                operator="create_navigate_audit",
                step_summaries=create_steps + [("Navigate to Audit Log.", "Audit Log page is visible.")],
            ),
            _tb_case(
                "TB-028 Documents page direct workflow loads",
                "Open Documents directly and verify the documents workspace.",
                documents_url,
                [_visible("body"), _click(selector("templates_nav"))],
                [_assert_text("body", "Templates")],
                "Documents route can navigate back to Templates.",
                operator="documents_to_templates",
                step_summaries=[
                    ("Open Documents directly.", "Documents workspace loads."),
                    ("Navigate back to Templates.", "Templates workspace is visible."),
                ],
            ),
            _tb_case(
                "TB-029 Marketplace direct workflow loads",
                "Open Marketplace directly and verify navigation back to Templates.",
                marketplace_url,
                [_visible("body"), _click(selector("templates_nav"))],
                [_assert_text("body", "Templates")],
                "Marketplace route can navigate back to Templates.",
                operator="marketplace_to_templates",
                step_summaries=[
                    ("Open Marketplace directly.", "Marketplace workspace loads."),
                    ("Navigate back to Templates.", "Templates workspace is visible."),
                ],
            ),
            _tb_case(
                "TB-030 Audit direct workflow loads",
                "Open Audit Log directly and verify navigation back to Templates.",
                audit_url,
                [_visible("body"), _click(selector("templates_nav"))],
                [_assert_text("body", "Templates")],
                "Audit route can navigate back to Templates.",
                operator="audit_to_templates",
                step_summaries=[
                    ("Open Audit Log directly.", "Audit workspace loads."),
                    ("Navigate back to Templates.", "Templates workspace is visible."),
                ],
            ),
        ]
    )

    return cases


def _template_builder_hybrid_testcases(
    requirement: str,
    design: str,
    default_target_url: str = "",
    source_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base_url = _template_builder_base_url(default_target_url)
    templates_url = f"{base_url}/templates"
    placeholders_url = f"{base_url}/registry/placeholders"
    documents_url = f"{base_url}/documents"
    marketplace_url = f"{base_url}/marketplace"
    audit_url = f"{base_url}/audit"

    _template_builder_gemini_scenario_groups(requirement, design, source_analysis)

    search_templates = selector("template_search")
    search_placeholders = selector("placeholder_search")
    new_template_button = selector("new_template_button")
    import_button = selector("import_template_button")
    template_name_input = selector("template_name_input")
    new_placeholder_button = selector("new_placeholder_button")
    placeholder_name_input = selector("placeholder_name_input")
    placeholder_sql_input = selector("placeholder_sql_input")
    placeholder_sample_input = selector("placeholder_sample_input")

    e2e_cases = _template_builder_e2e_testcases(
        templates_url,
        placeholders_url,
        documents_url,
        marketplace_url,
        audit_url,
    )
    limit = max(10, config.HYBRID_TESTCASE_LIMIT)
    return {"testcases": e2e_cases[:limit]}

    cases = [
        _tb_case(
            "TB-001 Templates workspace shell loads",
            "Open the Templates workspace and verify the main shell is visible.",
            templates_url,
            [_visible("body")],
            [_assert_text("body", "Templates"), _assert_text("body", "Document Studio")],
            "Templates workspace is visible.",
        ),
        _tb_case(
            "TB-002 Templates empty state renders",
            "Verify the template empty state appears when no templates are listed.",
            templates_url,
            [_visible("body")],
            [_assert_text("body", "No templates found")],
            "No templates found message is visible.",
        ),
        _tb_case(
            "TB-003 Template search accepts loan text",
            "Type a search term into the Templates search field.",
            templates_url,
            [_fill(search_templates, "Loan")],
            [{"selector": search_templates, "assertion_type": "value", "expected": "Loan"}],
            "Template search field contains Loan.",
            input1="Loan",
            operator="search",
        ),
        _tb_case(
            "TB-004 Template search accepts policy text",
            "Type another search term into the Templates search field.",
            templates_url,
            [_fill(search_templates, "Policy")],
            [{"selector": search_templates, "assertion_type": "value", "expected": "Policy"}],
            "Template search field contains Policy.",
            input1="Policy",
            operator="search",
        ),
        _tb_case(
            "TB-005 Template search no-result state remains visible",
            "Search for a non-existing template and verify the empty state remains visible.",
            templates_url,
            [_fill(search_templates, "zzzz-no-template")],
            [_assert_text("body", "No templates found")],
            "No-result state is visible.",
            input1="zzzz-no-template",
            operator="search",
        ),
        _tb_case(
            "TB-006 Status filter selects draft",
            "Select Draft in the status filter.",
            templates_url,
            [_select("main select >> nth=0", "draft")],
            [_assert_text("body", "Templates")],
            "Draft status filter can be selected.",
            input1="draft",
            operator="filter_status",
        ),
        _tb_case(
            "TB-007 Status filter selects published",
            "Select Published in the status filter.",
            templates_url,
            [_select("main select >> nth=0", "published")],
            [_assert_text("body", "Templates")],
            "Published status filter can be selected.",
            input1="published",
            operator="filter_status",
        ),
        _tb_case(
            "TB-008 Status filter selects archived",
            "Select Archived in the status filter.",
            templates_url,
            [_select("main select >> nth=0", "archived")],
            [_assert_text("body", "Templates")],
            "Archived status filter can be selected.",
            input1="archived",
            operator="filter_status",
        ),
        _tb_case(
            "TB-009 Format filter selects PDF",
            "Select PDF in the format filter.",
            templates_url,
            [_select("main select >> nth=1", "pdf")],
            [_assert_text("body", "Templates")],
            "PDF format filter can be selected.",
            input1="pdf",
            operator="filter_format",
        ),
        _tb_case(
            "TB-010 Format filter selects DOCX",
            "Select DOCX in the format filter.",
            templates_url,
            [_select("main select >> nth=1", "docx")],
            [_assert_text("body", "Templates")],
            "DOCX format filter can be selected.",
            input1="docx",
            operator="filter_format",
        ),
        _tb_case(
            "TB-011 Format filter selects XLSX",
            "Select XLSX in the format filter.",
            templates_url,
            [_select("main select >> nth=1", "xlsx")],
            [_assert_text("body", "Templates")],
            "XLSX format filter can be selected.",
            input1="xlsx",
            operator="filter_format",
        ),
        _tb_case(
            "TB-012 Format filter selects HTML",
            "Select HTML in the format filter.",
            templates_url,
            [_select("main select >> nth=1", "html")],
            [_assert_text("body", "Templates")],
            "HTML format filter can be selected.",
            input1="html",
            operator="filter_format",
        ),
        _tb_case(
            "TB-013 Format filter selects Markdown",
            "Select Markdown in the format filter.",
            templates_url,
            [_select("main select >> nth=1", "md")],
            [_assert_text("body", "Templates")],
            "Markdown format filter can be selected.",
            input1="md",
            operator="filter_format",
        ),
        _tb_case(
            "TB-014 Industry filter selects banking",
            "Select Banking in the industry filter.",
            templates_url,
            [_select("main select >> nth=2", "banking")],
            [_assert_text("body", "Templates")],
            "Banking industry filter can be selected.",
            input1="banking",
            operator="filter_industry",
        ),
        _tb_case(
            "TB-015 Industry filter selects insurance",
            "Select Insurance in the industry filter.",
            templates_url,
            [_select("main select >> nth=2", "insurance")],
            [_assert_text("body", "Templates")],
            "Insurance industry filter can be selected.",
            input1="insurance",
            operator="filter_industry",
        ),
        _tb_case(
            "TB-016 Industry filter selects healthcare",
            "Select Healthcare in the industry filter.",
            templates_url,
            [_select("main select >> nth=2", "healthcare")],
            [_assert_text("body", "Templates")],
            "Healthcare industry filter can be selected.",
            input1="healthcare",
            operator="filter_industry",
        ),
        _tb_case(
            "TB-017 New template modal opens",
            "Open the New Template modal.",
            templates_url,
            [_click(new_template_button)],
            [_assert_text("body", "New Template"), _assert_visible(template_name_input)],
            "New Template modal is visible.",
            operator="open_modal",
        ),
        _tb_case(
            "TB-018 New template name field accepts text",
            "Open the New Template modal and enter a template name.",
            templates_url,
            [_click(new_template_button), _fill(template_name_input, "Automation Draft Template")],
            [{"selector": template_name_input, "assertion_type": "value", "expected": "Automation Draft Template"}],
            "Template name field accepts text.",
            input1="Automation Draft Template",
            operator="type_name",
        ),
        _tb_case(
            "TB-019 New template modal can be cancelled",
            "Open and cancel the New Template modal.",
            templates_url,
            [_click(new_template_button), _click('button:has-text("Cancel")')],
            [_assert_visible(search_templates), _assert_text("body", "Templates")],
            "Templates list is visible after cancel.",
            operator="cancel_modal",
        ),
        _tb_case(
            "TB-020 Import template modal opens",
            "Open the Import Template modal.",
            templates_url,
            [_click(import_button)],
            [_assert_text("body", "Import Template"), _assert_text("body", "Upload File")],
            "Import Template modal is visible.",
            operator="open_import",
        ),
        _tb_case(
            "TB-021 Import template URL workflow is reachable",
            "Open Import Template and switch to the URL workflow.",
            templates_url,
            [_click(import_button), _click('button:has-text("Import from URL")')],
            [_assert_text("body", "Public URL")],
            "Import from URL workflow is visible.",
            operator="import_url",
        ),
        _tb_case(
            "TB-022 Import template modal can be cancelled",
            "Open and cancel the Import Template modal.",
            templates_url,
            [_click(import_button), _click('button:has-text("Cancel")')],
            [_assert_visible(search_templates), _assert_text("body", "Templates")],
            "Templates list is visible after cancelling import.",
            operator="cancel_import",
        ),
        _tb_case(
            "TB-023 Navigate to Placeholder Registry",
            "Use side navigation to open Placeholder Registry.",
            templates_url,
            [_click('a[href="/registry/placeholders"]')],
            [_assert_text("body", "Placeholder Registry")],
            "Placeholder Registry page is visible.",
            operator="navigate",
        ),
        _tb_case(
            "TB-024 Placeholder Registry shell loads",
            "Open Placeholder Registry directly.",
            placeholders_url,
            [_visible("body")],
            [_assert_text("body", "Placeholder Registry"), _assert_text("body", "Connected Datasources")],
            "Placeholder Registry shell is visible.",
        ),
        _tb_case(
            "TB-025 Placeholder search accepts customer text",
            "Search placeholders by customer.",
            placeholders_url,
            [_fill(search_placeholders, "customer")],
            [{"selector": search_placeholders, "assertion_type": "value", "expected": "customer"}],
            "Placeholder search contains customer.",
            input1="customer",
            operator="search_placeholder",
        ),
        _tb_case(
            "TB-026 Placeholder search no-result state remains visible",
            "Search for a non-existing placeholder.",
            placeholders_url,
            [_fill(search_placeholders, "zzzz-no-placeholder")],
            [_assert_text("body", "No placeholders yet")],
            "Placeholder empty state remains visible.",
            input1="zzzz-no-placeholder",
            operator="search_placeholder",
        ),
        _tb_case(
            "TB-027 New placeholder modal opens",
            "Open the New Placeholder modal.",
            placeholders_url,
            [_click(new_placeholder_button)],
            [_assert_text("body", "New Placeholder"), _assert_visible(placeholder_name_input)],
            "New Placeholder modal is visible.",
            operator="open_placeholder_modal",
        ),
        _tb_case(
            "TB-028 Placeholder name field accepts text",
            "Open New Placeholder and enter a placeholder name.",
            placeholders_url,
            [_click(new_placeholder_button), _fill(placeholder_name_input, "automation_customer_name")],
            [{"selector": placeholder_name_input, "assertion_type": "value", "expected": "automation_customer_name"}],
            "Placeholder name field accepts text.",
            input1="automation_customer_name",
            operator="type_placeholder_name",
        ),
        _tb_case(
            "TB-029 Placeholder SQL field accepts query text",
            "Open New Placeholder and enter SQL query text.",
            placeholders_url,
            [_click(new_placeholder_button), _fill(placeholder_sql_input, "SELECT full_name FROM crm.customers")],
            [{"selector": placeholder_sql_input, "assertion_type": "value", "expected": "SELECT full_name FROM crm.customers"}],
            "Placeholder SQL field accepts query text.",
            input1="SELECT full_name FROM crm.customers",
            operator="type_sql",
        ),
        _tb_case(
            "TB-030 Placeholder sample field accepts fallback text",
            "Open New Placeholder and enter fallback sample text.",
            placeholders_url,
            [_click(new_placeholder_button), _fill(placeholder_sample_input, "Sample Customer")],
            [{"selector": placeholder_sample_input, "assertion_type": "value", "expected": "Sample Customer"}],
            "Placeholder sample field accepts text.",
            input1="Sample Customer",
            operator="type_sample",
        ),
        _tb_case(
            "TB-031 Placeholder modal can be cancelled",
            "Open and cancel the New Placeholder modal.",
            placeholders_url,
            [_click(new_placeholder_button), _click('button:has-text("Cancel")')],
            [_assert_visible(search_placeholders), _assert_text("body", "Placeholder Registry")],
            "Placeholder Registry list is visible after cancel.",
            operator="cancel_placeholder",
        ),
        _tb_case(
            "TB-032 Navigate to Documents",
            "Use side navigation to open Documents.",
            templates_url,
            [_click('a[href="/documents"]')],
            [_assert_text("body", "Documents")],
            "Documents page is visible.",
            operator="navigate",
        ),
        _tb_case(
            "TB-033 Documents page loads directly",
            "Open Documents directly.",
            documents_url,
            [_visible("body")],
            [_assert_text("body", "Documents")],
            "Documents page loads.",
        ),
        _tb_case(
            "TB-034 Navigate to Marketplace",
            "Use side navigation to open Marketplace.",
            templates_url,
            [_click('a[href="/marketplace"]')],
            [_assert_text("body", "Marketplace")],
            "Marketplace page is visible.",
            operator="navigate",
        ),
        _tb_case(
            "TB-035 Marketplace page loads directly",
            "Open Marketplace directly.",
            marketplace_url,
            [_visible("body")],
            [_assert_text("body", "Marketplace")],
            "Marketplace page loads.",
        ),
        _tb_case(
            "TB-036 Navigate to Audit Log",
            "Use side navigation to open Audit Log.",
            templates_url,
            [_click('a[href="/audit"]')],
            [_assert_text("body", "Audit")],
            "Audit Log page is visible.",
            operator="navigate",
        ),
        _tb_case(
            "TB-037 Audit Log page loads directly",
            "Open Audit Log directly.",
            audit_url,
            [_visible("body")],
            [_assert_text("body", "Audit")],
            "Audit Log page loads.",
        ),
        _tb_case(
            "TB-038 Navigate back to Templates from Documents",
            "Open Documents and return to Templates from side navigation.",
            documents_url,
            [_click('a[href="/templates"]')],
            [_assert_text("body", "Templates"), _assert_visible(search_templates)],
            "Templates page is visible after navigating back.",
            operator="navigate",
        ),
        _tb_case(
            "TB-039 Combined template search and filters remain stable",
            "Search templates, select status, and select format.",
            templates_url,
            [
                _fill(search_templates, "Loan"),
                _select("main select >> nth=0", "draft"),
                _select("main select >> nth=1", "pdf"),
            ],
            [_assert_text("body", "Templates")],
            "Templates page remains stable after combined filters.",
            input1="Loan",
            input2="pdf",
            operator="combined_filter",
        ),
        _tb_case(
            "TB-040 Source-backed template workflow coverage smoke",
            "Cover source-discovered template workflow through stable UI signals.",
            templates_url,
            [_visible("body")],
            [_assert_text("body", "Templates"), _assert_text("body", "0 templates")],
            "Source-backed template workflow smoke check passes.",
        ),
    ]

    limit = max(10, config.HYBRID_TESTCASE_LIMIT)
    return {"testcases": cases[:limit]}


def _extract_json(raw_text: str) -> dict[str, Any]:
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def validate_testcase_json(
    data: Any,
    default_target_url: str = "",
    min_valid_testcases: int = 3,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("OpenAI response must be a JSON object.")

    testcases = data.get("testcases")
    if not isinstance(testcases, list) or not testcases:
        raise ValueError("JSON must contain a non-empty testcases list.")

    valid_testcases: list[dict[str, Any]] = []
    for index, testcase in enumerate(testcases, start=1):
        try:
            if not isinstance(testcase, dict):
                raise ValueError(f"Testcase {index} must be an object.")
            for key in ("name", "summary", "steps", "testdata"):
                if key not in testcase:
                    raise ValueError(f"Testcase {index} is missing '{key}'.")
            if not str(testcase["name"]).strip():
                raise ValueError(f"Testcase {index} has an empty name.")
            if not isinstance(testcase["steps"], list) or not testcase["steps"]:
                raise ValueError(f"Testcase {index} must include at least one step.")
            for step_number, step in enumerate(testcase["steps"], start=1):
                if not isinstance(step, dict):
                    raise ValueError(f"Testcase {index}, step {step_number} must be an object.")
                if "actions" not in step or "expected_results" not in step:
                    raise ValueError(
                        f"Testcase {index}, step {step_number} needs actions and expected_results."
                    )
            testdata = testcase["testdata"]
            if not isinstance(testdata, dict):
                raise ValueError(f"Testcase {index} testdata must be an object.")
            if not testdata.get("actions") and isinstance(testcase.get("actions"), list):
                testdata["actions"] = testcase.get("actions", [])
            if not testdata.get("assertions") and isinstance(testcase.get("assertions"), list):
                testdata["assertions"] = testcase.get("assertions", [])
            testcase["testdata"] = _normalize_testdata(
                testdata,
                testcase.get("steps", []),
                default_target_url=default_target_url,
            )
            valid_testcases.append(testcase)
        except ValueError as exc:
            log_error(f"Skipping invalid generated testcase #{index}: {exc}")
            continue

    if len(valid_testcases) < min_valid_testcases:
        raise ValueError(
            f"Only {len(valid_testcases)} executable testcase(s) were valid. "
            f"At least {min_valid_testcases} are required before uploading or executing."
        )
    data["testcases"] = valid_testcases
    return data


def _dedupe_testcases(testcases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen = set()
    for testcase in testcases:
        name = " ".join(str(testcase.get("name", "")).strip().lower().split())
        summary = " ".join(str(testcase.get("summary", "")).strip().lower().split())
        key = name or summary
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(testcase)
    return deduped


def _split_large_text(text: str, chunk_size: int) -> list[str]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    chunks: list[str] = []
    current: list[str] = []
    current_size = 0

    for paragraph in paragraphs:
        paragraph_size = len(paragraph)
        if paragraph_size > chunk_size:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_size = 0
            for start in range(0, paragraph_size, chunk_size):
                chunks.append(paragraph[start : start + chunk_size])
            continue

        if current and current_size + paragraph_size + 2 > chunk_size:
            chunks.append("\n\n".join(current))
            current = [paragraph]
            current_size = paragraph_size
        else:
            current.append(paragraph)
            current_size += paragraph_size + 2

    if current:
        chunks.append("\n\n".join(current))
    return chunks or [text]


def _compress_requirement_for_generation(requirement: str, max_chars: int = 7000) -> str:
    lines = [line.strip() for line in requirement.splitlines() if line.strip()]
    kept: list[str] = []
    seen = set()
    for line in lines:
        normalized = re.sub(r"\bsection\s+\d+\b", "section #", line.lower())
        normalized = re.sub(r"\d+", "#", normalized)
        if normalized in seen and not re.match(r"(?i)^(module|feature|requirement|flow|section)\b", line):
            continue
        seen.add(normalized)
        kept.append(line)
        if sum(len(item) + 1 for item in kept) >= max_chars:
            break
    compressed = "\n".join(kept)
    return compressed or requirement[:max_chars]


def _build_chunk_prompt(requirement_chunk: str, design: str, chunk_number: int, total_chunks: int) -> str:
    testcase_range = (
        f"{config.CHUNK_TESTCASES_MIN}"
        if config.CHUNK_TESTCASES_MIN == config.CHUNK_TESTCASES_MAX
        else f"{config.CHUNK_TESTCASES_MIN} to {config.CHUNK_TESTCASES_MAX}"
    )
    return f"""
Return ONLY valid JSON. No markdown, no comments, no explanation.

Generate {testcase_range} automation-ready Playwright UI testcase(s) from this requirement chunk.
This is chunk {chunk_number} of {total_chunks}; focus only on behavior in this chunk.

Required JSON:
{{
  "testcases": [
    {{
      "name": "",
      "summary": "",
      "steps": [
        {{
          "actions": "",
          "expected_results": ""
        }}
      ],
      "testdata": {{
        "input1": "",
        "input2": "",
        "operator": "",
        "expected": "",
        "target_url": "",
        "selectors": {{
          "field1": "",
          "field2": "",
          "operator": "",
          "submit": "",
          "result": "",
          "clear": ""
        }},
        "actions": [
          {{
            "selector": "",
            "action": "fill | click | select | check | assert_text | assert_visible",
            "value": ""
          }}
        ],
        "assertions": [
          {{
            "selector": "",
            "assertion_type": "text | visible | url | value",
            "expected": ""
          }}
        ]
      }}
    }}
  ]
}}

Rules:
- Every testcase must include target_url, actions, assertions, and expected.
- Use stable selectors from the design when available.
- Do not invent features outside this chunk.
- Do not use calculator, SauceDemo, or unrelated demo data.
- If exact selectors are not in the design, infer practical CSS or role/text selectors from the UI names.

Requirement chunk:
{requirement_chunk}

Design:
{design}
"""


def _generate_chunked_testcases(requirement: str, design: str) -> dict[str, Any]:
    compressed_requirement = _compress_requirement_for_generation(requirement)
    if len(compressed_requirement) + len(design) < len(requirement) + len(design):
        log_info(
            "Compressed repetitive large requirement from "
            f"{len(requirement)} to {len(compressed_requirement)} chars before generation."
        )

    if len(compressed_requirement) + len(design) <= config.LARGE_DOCUMENT_CHARS:
        log_info("Compressed requirement is small enough for a single generation request.")
        return _generate_with_configured_provider(_build_generation_prompt(compressed_requirement, design))

    chunks = _split_large_text(compressed_requirement, config.DOCUMENT_CHUNK_CHARS)
    all_testcases: list[dict[str, Any]] = []
    chunk_report: list[dict[str, Any]] = []

    log_info(
        f"Large requirement detected ({len(requirement) + len(design)} chars). "
        f"Generating testcases in {len(chunks)} chunk(s)."
    )

    for index, chunk in enumerate(chunks, start=1):
        log_info(f"Generating testcases for requirement chunk {index}/{len(chunks)}.")
        prompt = _build_chunk_prompt(chunk, design, index, len(chunks))
        raw = _generate_with_configured_provider(
            prompt,
            min_valid_testcases=config.CHUNK_TESTCASES_MIN,
        )
        try:
            validated = validate_testcase_json(
                raw,
                min_valid_testcases=config.CHUNK_TESTCASES_MIN,
            )
            generated = validated["testcases"]
            all_testcases.extend(generated)
            chunk_report.append(
                {
                    "chunk": index,
                    "status": "success",
                    "chars": len(chunk),
                    "testcases": len(generated),
                }
            )
            log_success(f"Chunk {index}/{len(chunks)} generated {len(generated)} testcase(s).")
        except Exception as exc:
            chunk_report.append(
                {
                    "chunk": index,
                    "status": "failed",
                    "chars": len(chunk),
                    "error": str(exc),
                }
            )
            log_error(f"Chunk {index}/{len(chunks)} failed validation: {exc}")

    deduped = _dedupe_testcases(all_testcases)
    if config.MAX_CHUNKED_TESTCASES > 0:
        deduped = deduped[: config.MAX_CHUNKED_TESTCASES]

    report = {
        "requirement_chars": len(requirement),
        "compressed_requirement_chars": len(compressed_requirement),
        "design_chars": len(design),
        "chunks": len(chunks),
        "generated_before_dedupe": len(all_testcases),
        "generated_after_dedupe": len(deduped),
        "max_chunked_testcases": config.MAX_CHUNKED_TESTCASES,
        "chunk_results": chunk_report,
    }
    CHUNK_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHUNK_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if not deduped:
        raise ValueError("Large-document chunking did not produce any valid testcases.")
    return {"testcases": deduped}


def _derive_expected_value(normalized: dict[str, Any], fallback_steps: list[dict[str, Any]] | None) -> str:
    if normalized.get("expected"):
        return str(normalized.get("expected", "")).strip()

    if normalized["assertions"]:
        first_assertion = normalized["assertions"][0]
        if isinstance(first_assertion, dict):
            derived = str(
                first_assertion.get("expected")
                or first_assertion.get("expected_text")
                or first_assertion.get("expected_from_testdata")
                or ""
            ).strip()
            if derived:
                return derived

    selectors = normalized.get("selectors", {})
    if isinstance(selectors, dict):
        derived = str(selectors.get("result", "")).strip()
        if derived:
            return derived

    for action in normalized["actions"]:
        if not isinstance(action, dict):
            continue
        action_name = str(action.get("action", "")).strip().lower()
        if action_name in {"assert_text", "assert_value", "assert_url"}:
            derived = str(
                action.get("value")
                or action.get("text")
                or action.get("expected")
                or action.get("expected_from_testdata")
                or ""
            ).strip()
            if derived:
                return derived

    for step in fallback_steps or []:
        if isinstance(step, dict):
            derived = str(step.get("expected_results", "")).strip()
            if derived:
                return derived

    return ""


def _normalize_testdata(
    testdata: dict[str, Any],
    fallback_steps: list[dict[str, Any]] | None = None,
    default_target_url: str = "",
) -> dict[str, Any]:
    normalized = dict(testdata)
    normalized.setdefault("input1", "")
    normalized.setdefault("input2", "")
    normalized.setdefault("operator", "")
    normalized.setdefault("expected", "")
    normalized.setdefault("target_url", "")
    normalized.setdefault("selectors", {})
    normalized.setdefault("actions", [])
    normalized.setdefault("assertions", [])

    for key in ("input1", "input2", "operator", "expected", "target_url"):
        normalized[key] = str(normalized.get(key, ""))
    if not isinstance(normalized["selectors"], dict):
        normalized["selectors"] = {}
    if not isinstance(normalized["actions"], list):
        normalized["actions"] = []
    if not isinstance(normalized["assertions"], list):
        normalized["assertions"] = []
    if not normalized["expected"]:
        normalized["expected"] = _derive_expected_value(normalized, fallback_steps)
    if not normalized["expected"]:
        raise ValueError("Each testcase must include an expected result in testdata.")
    if not normalized["target_url"]:
        searchable_values = []
        for step in fallback_steps or []:
            if isinstance(step, dict):
                searchable_values.extend([str(step.get("actions", "")), str(step.get("expected_results", ""))])
        for value in searchable_values:
            match = URL_PATTERN.search(value)
            if match:
                normalized["target_url"] = _clean_url(match.group(0))
                break
    if not normalized["target_url"] and default_target_url:
        normalized["target_url"] = default_target_url
    if not normalized["target_url"]:
        raise ValueError("Each executable UI testcase must include target_url from the requirement/design.")
    if not normalized["actions"]:
        raise ValueError("Each executable UI testcase must include Playwright-ready actions.")
    if not normalized["assertions"] and not normalized["selectors"].get("result"):
        raise ValueError("Each executable UI testcase must include assertions or selectors.result.")
    return normalized


def _build_generation_prompt(requirement: str, design: str) -> str:
    merged_context = f"Requirement:\n{requirement}\n\nDesign:\n{design}"
    return f"""
You are a senior QA automation architect and Playwright automation engineer.

Analyze the provided requirement and design documents and generate automation-ready
test cases for the described web application. The output will be used by a
pipeline that uploads test cases and dynamic test data into TestLink, then
generates and executes Playwright pytest scripts from TestLink data.

Return ONLY strict JSON. Do not include markdown, comments, explanations, or extra text.

Required JSON structure:
{{
  "testcases": [
    {{
      "name": "",
      "summary": "",
      "steps": [
        {{
          "actions": "",
          "expected_results": ""
        }}
      ],
      "testdata": {{
        "input1": "",
        "input2": "",
        "operator": "",
        "expected": "",
        "target_url": "",
        "selectors": {{
          "field1": "",
          "field2": "",
          "operator": "",
          "submit": "",
          "result": "",
          "clear": ""
        }},
        "actions": [
          {{
            "selector": "",
            "action": "fill | click | select | check | assert_text | assert_visible",
            "value": ""
          }}
        ],
        "assertions": [
          {{
            "selector": "",
            "assertion_type": "text | visible | url | value",
            "expected": ""
          }}
        ]
      }}
    }}
  ]
}}

Rules:
- Generate exactly 5 practical, independent testcases.
- Generate strictly from the requirement and design. Do not invent unsupported features.
- Cover positive, negative, boundary, validation, error-handling, and business-critical scenarios.
- Every testcase must include meaningful dynamic testdata and deterministic expected results.
- Every testcase must include Playwright-ready selectors, actions, and assertions for the application in the requirement/design.
- Prefer selectors in this order: data-testid, id, name, aria-label, placeholder, label text, role/text.
- Avoid brittle XPath unless no stable selector can be inferred.
- target_url is mandatory for every web UI testcase when the requirement/design gives an application URL.
- Do not use calculator, SauceDemo, or any sample/demo site unless that exact application appears in the requirement/design.
- For non-calculator requirements, map the primary input values into input1/input2, the main event into operator,
  and the expected UI outcome into expected, while adding executable actions/assertions for the required application.
- Action value may be a literal or a reference like input1, input2, operator, or expected.
- JSON must be parseable with Python json.loads and must not contain trailing commas.

Context:
{merged_context}
"""


def _generate_with_openai(prompt: str) -> dict[str, Any]:
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is missing.")

    from openai import OpenAI

    client = OpenAI(api_key=config.OPENAI_API_KEY)
    response = client.chat.completions.create(
        model=config.OPENAI_MODEL,
        messages=[
            {
                "role": "system",
                "content": "You generate only valid JSON for test automation.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    raw_content = response.choices[0].message.content or ""
    return _extract_json(raw_content)


def _generate_with_gemini(prompt: str) -> dict[str, Any]:
    if not config.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing.")

    import google.generativeai as genai

    genai.configure(api_key=config.GEMINI_API_KEY)
    model = genai.GenerativeModel(config.GEMINI_MODEL)
    response = model.generate_content(
        prompt,
        generation_config={
            "temperature": 0.2,
            "response_mime_type": "application/json",
        },
    )
    return _extract_json(response.text or "")


def _generate_with_deepseek(prompt: str) -> dict[str, Any]:
    if not config.DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY is missing.")

    from openai import OpenAI

    client = OpenAI(
        api_key=config.DEEPSEEK_API_KEY,
        base_url=config.DEEPSEEK_BASE_URL,
    )
    response = client.chat.completions.create(
        model=config.DEEPSEEK_MODEL,
        messages=[
            {
                "role": "system",
                "content": "You generate only valid JSON for test automation.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    raw_content = response.choices[0].message.content or ""
    return _extract_json(raw_content)


def _generate_with_ollama(prompt: str) -> dict[str, Any]:
    request_body = json.dumps(
        {
            "model": config.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.2,
                "num_predict": config.OLLAMA_NUM_PREDICT,
            },
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{config.OLLAMA_BASE_URL.rstrip('/')}/api/generate",
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.OLLAMA_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "Unable to connect to Ollama. Install Ollama, start it, and run "
            f"'ollama pull {config.OLLAMA_MODEL}'."
        ) from exc
    return _extract_json(str(payload.get("response", "")))


def _call_provider(provider: str, prompt: str) -> dict[str, Any]:
    if provider == "ollama":
        log_info(f"Generating testcases using local Ollama model: {config.OLLAMA_MODEL}")
        return _generate_with_ollama(prompt)
    if provider == "gemini":
        log_info(f"Generating testcases using Gemini model: {config.GEMINI_MODEL}")
        return _generate_with_gemini(prompt)
    if provider == "deepseek":
        log_info(f"Generating testcases using DeepSeek model: {config.DEEPSEEK_MODEL}")
        return _generate_with_deepseek(prompt)
    if provider == "openai":
        log_info(f"Generating testcases using OpenAI model: {config.OPENAI_MODEL}")
        return _generate_with_openai(prompt)
    raise ValueError(f"Unsupported AI provider: {provider}")


def _trim_for_retry(value: Any, max_chars: int = 6000) -> str:
    try:
        text = json.dumps(value, indent=2)
    except TypeError:
        text = str(value)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...truncated..."


def _build_correction_prompt(
    original_prompt: str,
    invalid_response: Any,
    validation_error: Exception,
    min_valid_testcases: int = 3,
) -> str:
    return f"""
{original_prompt}

Correction retry:
The previous AI output was rejected by strict validation and was NOT uploaded to TestLink.
Fix the output now. Return ONLY corrected strict JSON using the exact required schema.

Validation error:
{validation_error}

Invalid output:
{_trim_for_retry(invalid_response)}

Mandatory correction rules:
- Keep the testcases strictly based on the same requirement/design context above.
- Include at least {min_valid_testcases} executable testcase(s).
- Every testcase must have name, summary, steps, and testdata.
- Every step must have actions and expected_results.
- Every testdata object must include target_url, actions, assertions, and expected.
- Every action must include selector, action, and value.
- Every assertion must include selector, assertion_type, and expected.
- Do not use calculator, SauceDemo, or unrelated demo data unless explicitly present in the requirement/design.
- Return parseable JSON only. No markdown, no comments, no explanation.
"""


def _generate_validated_with_provider(
    provider: str,
    prompt: str,
    default_target_url: str = "",
    min_valid_testcases: int = 3,
) -> dict[str, Any]:
    current_prompt = prompt
    attempts = max(0, config.AI_CORRECTION_RETRIES) + 1
    last_error: Exception | None = None
    last_candidate: Any = None

    for attempt in range(1, attempts + 1):
        try:
            if attempt > 1:
                log_info(
                    f"Retrying {provider} generation with correction prompt "
                    f"({attempt - 1}/{config.AI_CORRECTION_RETRIES})."
                )
            last_candidate = _call_provider(provider, current_prompt)
            return validate_testcase_json(
                last_candidate,
                default_target_url=default_target_url,
                min_valid_testcases=min_valid_testcases,
            )
        except Exception as exc:
            last_error = exc
            if attempt >= attempts:
                break
            log_error(f"{provider} output failed validation: {exc}")
            current_prompt = _build_correction_prompt(
                prompt,
                last_candidate,
                exc,
                min_valid_testcases=min_valid_testcases,
            )

    raise RuntimeError(
        f"{provider} did not produce valid executable testcases after {attempts} attempt(s): {last_error}"
    )


def _generate_with_configured_provider(
    prompt: str,
    default_target_url: str = "",
    min_valid_testcases: int = 3,
) -> dict[str, Any]:
    if config.AI_PROVIDER == "auto":
        errors = []
        providers = ["ollama"]
        if config.DEEPSEEK_API_KEY:
            providers.append("deepseek")
        if config.GEMINI_API_KEY:
            providers.append("gemini")
        if config.OPENAI_API_KEY:
            providers.append("openai")

        for provider in providers:
            try:
                log_info(f"Auto provider: trying {provider}.")
                return _generate_validated_with_provider(
                    provider,
                    prompt,
                    default_target_url=default_target_url,
                    min_valid_testcases=min_valid_testcases,
                )
            except Exception as exc:
                errors.append(f"{provider}: {exc}")
                log_error(f"Auto provider {provider} failed: {exc}")
        raise RuntimeError("All configured AI providers failed. " + " | ".join(errors))

    if config.AI_PROVIDER == "gemini":
        return _generate_validated_with_provider(
            "gemini",
            prompt,
            default_target_url=default_target_url,
            min_valid_testcases=min_valid_testcases,
        )
    if config.AI_PROVIDER == "ollama":
        return _generate_validated_with_provider(
            "ollama",
            prompt,
            default_target_url=default_target_url,
            min_valid_testcases=min_valid_testcases,
        )
    if config.AI_PROVIDER == "deepseek":
        return _generate_validated_with_provider(
            "deepseek",
            prompt,
            default_target_url=default_target_url,
            min_valid_testcases=min_valid_testcases,
        )
    if config.AI_PROVIDER in {"openai", "gpt41mini"}:
        return _generate_validated_with_provider(
            "openai",
            prompt,
            default_target_url=default_target_url,
            min_valid_testcases=min_valid_testcases,
        )
    raise ValueError("Unsupported AI_PROVIDER. Use 'auto', 'ollama', 'gemini', 'deepseek', 'openai', or 'gpt41mini'.")


def generate_testcases(
    requirement: str,
    design: str,
    source_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prompt = _build_generation_prompt(requirement, design)
    default_target_url = ""
    target_match = URL_PATTERN.search(f"{requirement}\n{design}")
    if target_match:
        default_target_url = _clean_url(target_match.group(0))
    if config.TARGET_APPLICATION_URL:
        default_target_url = _clean_url(config.TARGET_APPLICATION_URL)
    if config.TEMPLATE_BUILDER_HYBRID_GENERATION and _is_template_builder_project():
        log_info("Generating Template Builder hybrid testcases using Gemini coverage plus local verified selectors.")
        testcases = _template_builder_hybrid_testcases(
            requirement,
            design,
            default_target_url=default_target_url,
            source_analysis=source_analysis,
        )
        validated = validate_testcase_json(testcases, default_target_url=default_target_url)
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(validated, indent=2), encoding="utf-8")
        log_success(f"Validated testcases saved to {OUTPUT_PATH}.")
        return validated
    if config.USE_RULE_BASED_GENERATION:
        log_info("Generating testcases using local rule-based generator.")
        testcases = _rule_based_testcases(
            requirement,
            design,
            default_target_url=default_target_url,
            source_analysis=source_analysis,
        )
        validated = validate_testcase_json(testcases, default_target_url=default_target_url)
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(validated, indent=2), encoding="utf-8")
        log_success(f"Validated testcases saved to {OUTPUT_PATH}.")
        return validated
    use_chunking = (
        config.ENABLE_LARGE_DOCUMENT_CHUNKING
        and len(requirement) + len(design) >= config.LARGE_DOCUMENT_CHARS
    )

    if use_chunking:
        try:
            testcases = _generate_chunked_testcases(requirement, design)
        except Exception as exc:
            if not config.ALLOW_DEMO_FALLBACK:
                raise RuntimeError(
                    "Large-document chunked generation failed, so the pipeline stopped before "
                    f"uploading/executing stale cases. Details: {exc}"
                ) from exc
            log_error(
                f"Large-document chunked generation failed: {exc}. "
                "ALLOW_DEMO_FALLBACK=true, using demo calculator testcases."
            )
            testcases = _fallback_testcases()
    elif config.AI_PROVIDER in {"openai", "gpt41mini"} and not config.OPENAI_API_KEY:
        if not config.ALLOW_DEMO_FALLBACK:
            raise RuntimeError(
                "OPENAI_API_KEY is missing. Cannot generate requirement-specific testcases. "
                "Set OPENAI_API_KEY or set ALLOW_DEMO_FALLBACK=true only for demo calculator runs."
            )
        log_error("OPENAI_API_KEY is missing. ALLOW_DEMO_FALLBACK=true, using demo calculator testcases.")
        testcases = _fallback_testcases()
    elif config.AI_PROVIDER == "gemini" and not config.GEMINI_API_KEY:
        if not config.ALLOW_DEMO_FALLBACK:
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Cannot generate requirement-specific testcases. "
                "Set GEMINI_API_KEY or set ALLOW_DEMO_FALLBACK=true only for demo calculator runs."
            )
        log_error("GEMINI_API_KEY is missing. ALLOW_DEMO_FALLBACK=true, using demo calculator testcases.")
        testcases = _fallback_testcases()
    elif config.AI_PROVIDER == "deepseek" and not config.DEEPSEEK_API_KEY:
        if not config.ALLOW_DEMO_FALLBACK:
            raise RuntimeError(
                "DEEPSEEK_API_KEY is missing. Cannot generate requirement-specific testcases. "
                "Set DEEPSEEK_API_KEY or set ALLOW_DEMO_FALLBACK=true only for demo calculator runs."
            )
        log_error("DEEPSEEK_API_KEY is missing. ALLOW_DEMO_FALLBACK=true, using demo calculator testcases.")
        testcases = _fallback_testcases()
    elif config.AI_PROVIDER == "ollama":
        try:
            testcases = _generate_with_configured_provider(prompt, default_target_url=default_target_url)
        except Exception as exc:
            if not config.ALLOW_DEMO_FALLBACK:
                raise RuntimeError(
                    "ollama generation failed, so the pipeline stopped before uploading/executing "
                    f"stale demo calculator cases. Fix ollama setup and rerun. Details: {exc}"
                ) from exc
            log_error(
                f"ollama generation failed: {exc}. "
                "ALLOW_DEMO_FALLBACK=true, using demo calculator testcases."
            )
            testcases = _fallback_testcases()
    else:
        try:
            testcases = _generate_with_configured_provider(prompt, default_target_url=default_target_url)
        except Exception as exc:
            if not config.ALLOW_DEMO_FALLBACK:
                raise RuntimeError(
                    f"{config.AI_PROVIDER} generation failed, so the pipeline stopped before uploading/executing "
                    f"stale demo calculator cases. Fix AI provider setup and rerun. Details: {exc}"
                ) from exc
            log_error(
                f"{config.AI_PROVIDER} generation failed: {exc}. "
                "ALLOW_DEMO_FALLBACK=true, using demo calculator testcases."
            )
            testcases = _fallback_testcases()

    validated = validate_testcase_json(testcases, default_target_url=default_target_url)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(validated, indent=2), encoding="utf-8")
    log_success(f"Validated testcases saved to {OUTPUT_PATH}.")
    return validated
