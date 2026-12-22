"""Public parser adapters for native input and audited legacy output."""

from .native_office_xml import NativeOfficeXmlError, read_native_office_xml
from .native_pdf import (
    NativePdfError,
    read_native_pdf_pages,
    read_native_pdf_prefix,
    silence_pymupdf_diagnostics,
    validate_native_pdf,
)
from .pdf_page_aware import (
    PAGE_AWARE_PDF_PARSER_NAME,
    PageAwarePDFAdapterError,
    PageAwarePDFResult,
    adapt_pdf_pages,
)

__all__ = [
    "NativeOfficeXmlError",
    "NativePdfError",
    "PAGE_AWARE_PDF_PARSER_NAME",
    "PageAwarePDFAdapterError",
    "PageAwarePDFResult",
    "adapt_pdf_pages",
    "read_native_office_xml",
    "read_native_pdf_pages",
    "read_native_pdf_prefix",
    "silence_pymupdf_diagnostics",
    "validate_native_pdf",
]
