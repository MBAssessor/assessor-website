from typing import List, Optional
from sqlalchemy.orm import Session

from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.user import User
from app.repos.bap_user_certificates_repo import BapUserCertificatesRepo
from app.schemas.bap_user_certificates import (
    BapUserCertRequestCreate,
    BapUserCertRequestOut,
    BapUserCertRequestList,
)
from app.services.audit import log_event_system


class BapUserCertificatesService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BapUserCertificatesRepo(db)

    def create_request(self, user: User, request: BapUserCertRequestCreate) -> BapUserCertRequestOut:
        db_request = self.repo.create(user.id, request)

        # Log audit event
        log_event_system(
            db=self.db,
            event_type="bap_user_cert.request_created",
            client_id=user.client_id,
            user_id=user.id,
            meta_dict={
                "request_id": db_request.id,
                "generator_mode": db_request.generator_mode,
                "status": db_request.status,
            },
        )

        return BapUserCertRequestOut.model_validate(db_request)

    def get_request(self, request_id: int) -> Optional[BapUserCertRequestOut]:
        db_request = self.repo.get_by_id(request_id)
        if db_request:
            return BapUserCertRequestOut.model_validate(db_request)
        return None

    def list_user_requests(self, user: User, skip: int = 0, limit: int = 100) -> BapUserCertRequestList:
        requests = self.repo.list_by_user(user.id, skip, limit)
        return BapUserCertRequestList(
            items=[BapUserCertRequestOut.model_validate(r) for r in requests],
            total=len(requests),  # For simplicity, not calculating total count
        )

    def list_all_requests(self, skip: int = 0, limit: int = 100) -> BapUserCertRequestList:
        requests = self.repo.list_all(skip, limit)
        return BapUserCertRequestList(
            items=[BapUserCertRequestOut.model_validate(r) for r in requests],
            total=len(requests),  # For simplicity, not calculating total count
        )
