"""Session-cookie staff-owned EX defaults; no declaration is mutated here."""

from fastapi import APIRouter, Depends, Request

from app.api.v1.endpoints.record_templates import staff
from app.core.deps import get_current_user, get_db
from app.services.declaration_preferences import PreferencePut, get_preference, put_preference


router = APIRouter(prefix="/declaration-preferences", tags=["declaration-preferences"])


@router.get("/me")
def my_declaration_preferences(db=Depends(get_db), current_user=Depends(get_current_user)):
    staff(current_user)
    return get_preference(db, client_id=current_user.client_id, user_id=current_user.id)


@router.put("/me")
def update_my_declaration_preferences(payload: PreferencePut, request: Request,
                                      db=Depends(get_db), current_user=Depends(get_current_user)):
    staff(current_user)
    return put_preference(db, client_id=current_user.client_id, user_id=current_user.id,
                          payload=payload, request=request)
