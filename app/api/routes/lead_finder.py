"""Lead Finder page (stage 5)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.pages import render
from app.database.session import get_db

router = APIRouter(include_in_schema=False)


@router.get("/lead-finder", response_class=HTMLResponse, name="page_lead_finder")
def lead_finder_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "lead_finder.html", "lead_finder", "Lead Finder")

