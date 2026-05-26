from __future__ import annotations


TEMPLATE_BUILDER_SELECTORS: dict[str, str] = {
    "app_body": "body",
    "templates_nav": 'a[href="/templates"]',
    "placeholder_registry_nav": 'a[href="/registry/placeholders"]',
    "documents_nav": 'a[href="/documents"]',
    "marketplace_nav": 'a[href="/marketplace"]',
    "audit_nav": 'a[href="/audit"]',
    "template_search": 'input[placeholder*="Search templates"]',
    "template_status_filter": "main select >> nth=0",
    "template_format_filter": "main select >> nth=1",
    "template_industry_filter": "main select >> nth=2",
    "new_template_button": 'button:has-text("+ New Template")',
    "import_template_button": 'button:has-text("Import")',
    "template_name_input": 'input[placeholder="e.g. Loan Closure Letter"]',
    "create_template_button": 'button:has-text("+ Create Template")',
    "template_format_pdf_button": 'button:has-text("PDF")',
    "template_format_docx_button": 'button:has-text("DOCX")',
    "template_format_xlsx_button": 'button:has-text("XLSX")',
    "template_format_html_button": 'button:has-text("HTML")',
    "template_format_md_button": 'button:has-text("MD")',
    "template_industry_select": "main select >> nth=3",
    "editor_back_button": 'button:has-text("Back")',
    "editor_save_draft_button": 'button:has-text("Save draft")',
    "editor_publish_button": 'button:has-text("Publish")',
    "editor_generate_button": 'button:has-text("Generate")',
    "editor_add_text_button": 'button:has-text("+ Text")',
    "editor_add_table_button": 'button:has-text("+ Table")',
    "editor_add_image_button": 'button:has-text("+ Image")',
    "editor_add_section_button": 'button:has-text("+ Section")',
    "preview_html_button": 'button:has-text("HTML")',
    "preview_pdf_button": 'button:has-text("PDF")',
    "preview_docx_button": 'button:has-text("DOCX")',
    "preview_desktop_button": 'button:has-text("Desktop")',
    "preview_tablet_button": 'button:has-text("Tablet")',
    "preview_mobile_button": 'button:has-text("Mobile")',
    "refresh_preview_button": 'button:has-text("Refresh Preview")',
    "cancel_button": 'button:has-text("Cancel")',
    "import_from_url_button": 'button:has-text("Import from URL")',
    "placeholder_search": 'input[placeholder="Search placeholders..."]',
    "new_placeholder_button": 'button:has-text("+ New Placeholder")',
    "placeholder_name_input": 'input[placeholder="e.g. customer_name"]',
    "placeholder_sql_input": 'textarea[placeholder*="SELECT full_name"]',
    "placeholder_sample_input": 'input[placeholder*="Run SQL"]',
}


def resolve_selector(selector: str, aliases: dict[str, str] | None = None) -> str:
    value = str(selector or "").strip()
    if not value:
        return value
    if aliases and value in aliases:
        return str(aliases[value] or "").strip()
    return TEMPLATE_BUILDER_SELECTORS.get(value, value)


def selector(name: str) -> str:
    return resolve_selector(name)
