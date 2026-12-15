"""«Перевірка сайтів» page (stage 6; named «Website Verification» before 12.2)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.pages import render
from app.database.session import get_db

router = APIRouter(include_in_schema=False)


@router.get("/verification", response_class=HTMLResponse, name="page_verification")
def verification_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "verification.html", "verification", "Перевірка сайтів")
