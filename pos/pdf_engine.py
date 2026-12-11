import base64
import mimetypes
import threading
from pathlib import Path
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from playwright.sync_api import sync_playwright

_PW_LOCK = threading.Lock()
_PLAYWRIGHT = None
_BROWSER = None


def _get_browser():
    global _PLAYWRIGHT, _BROWSER
    with _PW_LOCK:
        if _BROWSER is None or not _BROWSER.is_connected():
            if _PLAYWRIGHT is None:
                _PLAYWRIGHT = sync_playwright().start()
            _BROWSER = _PLAYWRIGHT.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                ],
            )
    return _BROWSER


def file_to_data_uri(file_path: str | Path | None) -> str:
    if not file_path:
        return ""
    path = Path(file_path)
    if not path.is_file():
        return ""
    mime_type, _ = mimetypes.guess_type(str(path))
    mime_type = mime_type or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _cached_logo_uri() -> str:
    if not hasattr(_cached_logo_uri, "_uri"):
        logo_path = finders.find("pos/img/big_choice_logo.png")
        _cached_logo_uri._uri = file_to_data_uri(logo_path)
    return _cached_logo_uri._uri


def render_invoice_pdf(context: dict) -> bytes:
    context["logo_data_uri"] = _cached_logo_uri()

    invoice = context["invoice"]
    items_data = []
    for item in invoice.items.all():
        bag_uri = ""
        if item.bag_image and getattr(item.bag_image, "path", None):
            bag_uri = file_to_data_uri(item.bag_image.path)
        items_data.append({"obj": item, "bag_data_uri": bag_uri})
    context["items_data"] = items_data

    html_content = render_to_string("pos/invoice_pdf.html", context)

    browser = _get_browser()
    with _PW_LOCK:
        page = browser.new_page()
        try:
            page.set_content(html_content, wait_until="domcontentloaded")
            pdf_bytes = page.pdf(
                format="A5",
                print_background=True,
                margin={
                    "top": "10mm",
                    "right": "10mm",
                    "bottom": "10mm",
                    "left": "10mm",
                },
            )
        finally:
            page.close()

    return pdf_bytes
