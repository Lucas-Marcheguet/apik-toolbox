"""
GAP to Odoo tool.

Exposes a single `router` (APIRouter) that the toolbox mounts at
  GET /tools/gap_to_odoo/

Upload an Excel file, edit its contents in-browser using pandas,
then export it back as an xlsx file.
"""
import logging
import io
import json
import warnings
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates

from .services.gap_to_odoo import gap_to_odoo, REQUIRED_EXCEL_COLUMNS

TOOL_DIR = Path(__file__).parent

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory=str(TOOL_DIR))

router = APIRouter()
# api_router = APIRouter(prefix="/api")
# router.include_router(api_router)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

@router.get("/")
async def index(request: Request):
    logger.info("Rendering index page")
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "request": request,
            "breadcrumbs": [
                {"label": "Home", "url": "/"},
                {"label": "GAP to Odoo", "url": "/tools/gap_to_odoo/"},
            ],
        },
    )


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------

ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb"}


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        logger.warning(f"Rejected file '{file.filename}' with unsupported extension '{suffix}'")
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix}")
    contents = await file.read()
    try:
        with warnings.catch_warnings():
            # openpyxl drops unsupported extensions (data validation, slicers) on read;
            # harmless here since only cell values are used.
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            sheets = pd.read_excel(io.BytesIO(contents), sheet_name=None, header=1)
        # Fuse all worksheets into one DataFrame (if multiple sheets exist)
        # Get worksheet only if you can find REQUIRED_EXCEL_COLUMNS in it, otherwise skip
        # Log all sheet.columns for debugging
        for sheet_name, sheet in sheets.items():
            if sheet is not None and not sheet.empty:
                logger.info(f"Sheet '{sheet_name}' columns: {list(sheet.columns)}")
        gap_sheets = [
            sheet for sheet in sheets.values()
            if sheet is not None and not sheet.empty and set(REQUIRED_EXCEL_COLUMNS).issubset(set(sheet.columns))
        ]
        if not gap_sheets:
            raise ValueError(f"No worksheet contains the required columns: {', '.join(REQUIRED_EXCEL_COLUMNS)}")
        df = pd.concat(gap_sheets, ignore_index=True)
        logger.info(f"Loaded {len(df)} rows from file '{file.filename}' after concatenating sheets")    
        df = gap_to_odoo(df)
    except Exception as exc:
        logger.error(f"Error processing file '{file.filename}': {exc}")
        raise HTTPException(status_code=400, detail=f"Error processing file: {exc}")
    
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    buf.seek(0)
    logger.info(f"Successfully processed file '{file.filename}' with {len(df)} rows and {len(df.columns)} columns")
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=converted_{file.filename}"},
    )
