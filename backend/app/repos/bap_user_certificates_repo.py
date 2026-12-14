from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.user import User
from app.schemas.bap_user_certificates import BapUserCertRequestCreate, BapUserCertRequestOut


class BapUserCertificatesRepo:
    def __init__(self, db: Session):
        self.db = db

    def create(self, user_id: int, request: BapUserCertRequestCreate) -> BapUserCertRequest:
        user = self.db.get(User, user_id)
        if user is None:
            raise ValueError("BAP request creator does not exist")
        db_request = BapUserCertRequest(
            **request.model_dump(),
            client_id=user.client_id,
            created_by_user_id=user_id,
            subject_cn=request.full_name,
            subject_given_name=request.first_name,
            subject_surname=request.last_name,
            san_email=request.email,
        )
        self.db.add(db_request)
        self.db.commit()
        self.db.refresh(db_request)
        return db_request

    def get_by_id(self, request_id: int) -> Optional[BapUserCertRequest]:
        return self.db.execute(
            select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
        ).scalar_one_or_none()

    def list_by_user(self, user_id: int, skip: int = 0, limit: int = 100) -> List[BapUserCertRequest]:
        return list(
            self.db.execute(
                select(BapUserCertRequest)
                .where(BapUserCertRequest.created_by_user_id == user_id)
                .offset(skip)
                .limit(limit)
            ).scalars()
        )

    def list_all(self, skip: int = 0, limit: int = 100) -> List[BapUserCertRequest]:
        return list(
            self.db.execute(
                select(BapUserCertRequest).offset(skip).limit(limit)
            ).scalars()
        )
