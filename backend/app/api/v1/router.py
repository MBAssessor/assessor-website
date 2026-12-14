from fastapi import APIRouter

from app.api.admin import order_submissions as admin_order_submissions
from app.api.v1.endpoints import (
    audit,
    ai_assist,
    accounting,
    auth,
    billing_events,
    orders,
    order_documents,
    order_timeline,
    order_document_coverages,
    order_drafts,
    projects,
    admin_clients,
    admin_client_emails,
    admin_client_contacts,
    admin_inbound_messages,
    admin_metrics,
    admin_audit_export,
    admin_integrations,
    admin_imap_poller,
    admin_imap_mailboxes,
    ops,
    validation_reports,
    submissions,
    submissions_admin,
    imdas_admin,
    em_vartai_admin,
    records,
    agent,
    bap_user_certificates,
)
from app.api.v1.endpoints.email_status import router as email_status_router

api_router = APIRouter()

api_router.include_router(auth.router, tags=["auth"])
api_router.include_router(audit.router, tags=["audit"])
api_router.include_router(projects.router, tags=["projects"])

api_router.include_router(orders.router, tags=["orders"])
api_router.include_router(order_documents.router, tags=["order_documents"])
api_router.include_router(order_timeline.router, tags=["order_timeline"])
api_router.include_router(order_document_coverages.router, tags=["order_document_coverages"])
api_router.include_router(order_drafts.router, tags=["order_drafts"])
api_router.include_router(order_drafts.draft_documents_router, tags=["draft_documents"])
api_router.include_router(ai_assist.router, tags=["ai_assist"])
api_router.include_router(validation_reports.router)
api_router.include_router(submissions.router, tags=["submissions"])
api_router.include_router(submissions_admin.router, tags=["submissions_admin"])
api_router.include_router(imdas_admin.router, tags=["imdas_admin"])
api_router.include_router(em_vartai_admin.router, tags=["em_vartai_admin"])
api_router.include_router(records.router, tags=["records"])
api_router.include_router(agent.router, tags=["agent"])
api_router.include_router(bap_user_certificates.router, tags=["bap_user_certificates"])
from app.api.v1.endpoints import bap_test_login
api_router.include_router(bap_test_login.router, tags=["bap_user_certificates"])

api_router.include_router(billing_events.router, tags=["billing_events"])
api_router.include_router(accounting.router, tags=["accounting"])

api_router.include_router(admin_clients.router, tags=["admin_clients"])
api_router.include_router(admin_client_emails.router, tags=["admin_client_emails"])
api_router.include_router(admin_client_contacts.router, tags=["admin_client_contacts"])
api_router.include_router(admin_inbound_messages.router, tags=["admin_inbound_messages"])
api_router.include_router(admin_metrics.router, tags=["admin_metrics"])
api_router.include_router(admin_audit_export.router, tags=["admin_audit_export"])
api_router.include_router(admin_integrations.router, tags=["admin_integrations"])
api_router.include_router(admin_imap_poller.router, tags=["admin_imap_poller"])
api_router.include_router(admin_imap_mailboxes.router, tags=["admin_imap_mailboxes"])
api_router.include_router(admin_order_submissions.router, tags=["admin_order_submissions"])
api_router.include_router(ops.router, tags=["ops"])

# Email status (MVP UI)
api_router.include_router(email_status_router, tags=["email_status"])

from app.api.v1.endpoints import bap_helper
api_router.include_router(bap_helper.router, tags=["bap_helper"])

from app.api.v1.endpoints import record_links
api_router.include_router(record_links.router, tags=["records"])

from app.api.v1.endpoints import record_templates
from app.api.v1.endpoints import record_working_copies
api_router.include_router(record_working_copies.router, tags=["records"])
api_router.include_router(record_templates.router, tags=["records"])
from app.api.v1.endpoints import form_operator_context
api_router.include_router(form_operator_context.router, tags=["records"])

from app.api.v1.endpoints import reference_data
api_router.include_router(reference_data.router)

from app.api.v1.endpoints import declaration_preferences
api_router.include_router(declaration_preferences.router)

# Read-only EX journal; existing session and same-client staff boundary.
from app.api.admin import em_journal
api_router.include_router(em_journal.router, tags=["admin_order_submissions"])

from app.api.admin import em_message_originals
api_router.include_router(em_message_originals.router, tags=["admin_order_submissions"])

from app.api.v1.endpoints import instruction_notices
api_router.include_router(instruction_notices.router)

from app.api.v1.endpoints import record_attachments
api_router.include_router(record_attachments.router)

from app.api.v1.endpoints import goods_catalogue
api_router.include_router(goods_catalogue.router)

from app.api.v1.endpoints import eori_checks
api_router.include_router(eori_checks.router)
