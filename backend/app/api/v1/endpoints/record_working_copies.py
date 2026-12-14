"""Private cookie-authenticated declaration working copies."""
from uuid import UUID
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.core.deps import get_db, require_roles
from app.domain.declarations.working_copies import (
    WorkingCopyIn, WorkingCopySaveIn, inspect_copy, list_copies, put_copy, archive_copy,
)

HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def private(request):
            try:
                response = await original(request)
                response.headers.update(HEADERS)
                return response
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), **HEADERS}
                raise
            except RequestValidationError as exc:
                raise HTTPException(422, 'working_copy_validation_failed', headers=HEADERS) from exc
            except Exception as exc:
                # Commit may have succeeded before its acknowledgement failed.
                raise HTTPException(503, 'working_copy_outcome_unknown', headers=HEADERS) from exc
        return private


router = APIRouter(prefix='/record-templates/working-copies', route_class=PrivateRoute)


def mutation(request, action):
    origin = urlsplit(request.headers.get('origin', ''))
    target = urlsplit(str(request.base_url))
    if (request.headers.get('x-record-form-action') != action or origin.scheme not in {'http', 'https'}
            or origin.scheme != target.scheme or origin.netloc != target.netloc
            or origin.path or origin.query or origin.fragment or origin.username or origin.password):
        raise HTTPException(403, 'working_copy_origin_required', headers=HEADERS)


@router.get('')
def recover(profile_id: str = Query(min_length=1, max_length=80), mode: Literal['new', 'edit', 'start'] = Query(),
            record_id: int | None = Query(default=None, gt=0), db=Depends(get_db), user=Depends(require_roles('admin', 'manager'))):
    if (mode == 'new') != (record_id is None):
        raise HTTPException(422, 'working_copy_scope_invalid')
    return list_copies(db, user, profile_id, mode, record_id)


@router.get('/{key}')
def inspect(key: UUID, db=Depends(get_db), user=Depends(require_roles('admin', 'manager'))):
    return inspect_copy(db, key, user)


@router.put('/{key}')
def put(key: UUID, payload: WorkingCopyIn, request: Request, db=Depends(get_db), user=Depends(require_roles('admin', 'manager'))):
    mutation(request, 'working-copy')
    return put_copy(db, key, user, payload, request)


@router.post('/{key}/save')
def save(key: UUID, payload: WorkingCopySaveIn, request: Request, db=Depends(get_db), user=Depends(require_roles('admin', 'manager'))):
    mutation(request, 'working-copy-save')
    return archive_copy(db, key, user, payload, request)
