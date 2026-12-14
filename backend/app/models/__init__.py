"""
Canonical SQLAlchemy model registry.

Importing this module must register every ORM model that participates in
Base.metadata so metadata population does not depend on endpoint imports or
other runtime side effects.
"""

from app.models.audit_log import AuditLog
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.billing_event import BillingEvent
from app.models.client import Client
from app.models.client_contact import ClientContact
from app.models.client_email import ClientEmail
from app.models.declaration import Declaration
from app.models.declaration_submission_attempt import DeclarationSubmissionAttempt
from app.models.draft_document import DraftDocument
from app.models.document_ingest import DocumentIngest
from app.models.imap_mailbox import ImapMailbox
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_document_coverage import OrderDocumentCoverage
from app.models.order_draft import OrderDraft
from app.models.order_draft_field import OrderDraftField
from app.models.order_goods_item import OrderGoodsItem
from app.models.order_status_event import OrderStatusEvent
from app.models.order_submission import OrderSubmission
from app.models.project import Project
from app.models.role import Role
from app.models.session import Session
from app.models.system_setting import SystemSetting
from app.models.staff_declaration_preference import StaffDeclarationPreference
from app.models.user import User

__all__ = [
    "AuditLog",
    "BapUserCertRequest",
    "BillingEvent",
    "Client",
    "ClientContact",
    "ClientEmail",
    "Declaration",
    "DeclarationSubmissionAttempt",
    "DraftDocument",
    "ImapMailbox",
    "InboundMessage",
    "InboundMessageAttachment",
    "Order",
    "OrderDocument",
    "OrderDocumentCoverage",
    "OrderDraft",
    "OrderDraftField",
    "OrderGoodsItem",
    "OrderStatusEvent",
    "OrderSubmission",
    "Project",
    "Role",
    "Session",
    "SystemSetting",
    "StaffDeclarationPreference",
    "User",
]
