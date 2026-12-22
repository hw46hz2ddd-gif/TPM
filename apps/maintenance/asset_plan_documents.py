"""Compare one candidate document list with the latest plan and equipment register."""

from uuid import UUID

from .activation_consistency import consistent_document_source
from .document_input import DocumentList, DocumentRow, prepare_documents
from .document_pages import analyze_pages
from .document_report import DocumentReport, build_document_report

__all__ = ["DocumentList", "DocumentRow", "DocumentReport", "preflight_plan_documents"]


def preflight_plan_documents(asset_id: UUID, *, candidate: DocumentList) -> DocumentReport:
    catalog = analyze_pages(prepare_documents(candidate))
    gaps, ledger = consistent_document_source(asset_id)
    return build_document_report(catalog, gaps, ledger)
