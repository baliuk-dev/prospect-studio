from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.categories import CategoryCreate, CategoryOut, CategoryUpdate
from app.services import categories as service

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryOut])
def list_categories(
    include_inactive: bool = False, db: Session = Depends(get_db)
) -> list[CategoryOut]:
    items = service.list_categories(db, include_inactive=include_inactive)
    return [service.category_out(item) for item in items]


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(data: CategoryCreate, db: Session = Depends(get_db)) -> CategoryOut:
    return service.category_out(service.create_category(db, data))


@router.get("/{category_id}", response_model=CategoryOut)
def read_category(category_id: int, db: Session = Depends(get_db)) -> CategoryOut:
    return service.category_out(service.get_category(db, category_id))


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int, data: CategoryUpdate, db: Session = Depends(get_db)
) -> CategoryOut:
    return service.category_out(service.update_category(db, category_id, data))


@router.delete("/{category_id}", status_code=204, response_class=Response)
def delete_category(category_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_category(db, category_id)
    return Response(status_code=204)

