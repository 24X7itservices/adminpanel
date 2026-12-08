import os
import shutil
import uuid
from decimal import Decimal
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form
from pydantic import BaseModel

from app.api.deps import SessionDep
from app import crud

router = APIRouter(tags=["Inventory"])

UPLOAD_DIR = "uploads/bills"
os.makedirs(UPLOAD_DIR, exist_ok=True)


class ProductCreate(BaseModel):
    name: str
    hsn: Optional[str] = None
    unit: str = "pcs"
    purchase_price: float = 0.0
    selling_price: float = 0.0
    current_stock: int = 0
    damaged_stock: int = 0
    reorder_level: int = 5
    status: str = "ACTIVE"


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    hsn: Optional[str] = None
    unit: Optional[str] = None
    purchase_price: Optional[float] = None
    selling_price: Optional[float] = None
    reorder_level: Optional[int] = None
    status: Optional[str] = None


class StatusUpdate(BaseModel):
    status: str


@router.get("/products")
def list_products(db: SessionDep):
    return crud.get_all_products(db)


@router.post("/products")
def add_product(payload: ProductCreate, db: SessionDep):
    return crud.create_product(db, payload.model_dump())


@router.put("/products/{product_id}")
def edit_product(product_id: int, payload: ProductUpdate, db: SessionDep):
    return crud.update_product(db, product_id, payload.model_dump(exclude_unset=True))


@router.patch("/products/{product_id}/status")
def change_product_status(product_id: int, payload: StatusUpdate, db: SessionDep):
    return crud.update_product_status(db, product_id, payload.status)


@router.delete("/products/{product_id}")
def remove_product(product_id: int, db: SessionDep):
    return crud.delete_product(db, product_id)


@router.get("/stock-movements")
def list_stock_movements(db: SessionDep):
    return crud.get_all_movements(db)


@router.post("/stock-movements")
async def create_stock_movement(
    db: SessionDep,
    product_id: int = Form(...),
    movement_type: str = Form(...),
    quantity: int = Form(...),
    unit_price: float = Form(0.0),
    is_sellable: str = Form("1"),
    reference_type: str = Form("MANUAL"),
    reference_id: str = Form(""),
    bill_number: Optional[str] = Form(None),
    supplier_name: Optional[str] = Form(None),
    reason: Optional[str] = Form(None),
    bill_file: Optional[UploadFile] = File(None),
):
    saved_file_path = None
    if bill_file and bill_file.filename:
        ext = os.path.splitext(bill_file.filename)[1]
        unique_name = f"{uuid.uuid4().hex}{ext}"
        disk_path = os.path.join(UPLOAD_DIR, unique_name)
        with open(disk_path, "wb") as buffer:
            shutil.copyfileobj(bill_file.file, buffer)
        saved_file_path = f"/uploads/bills/{unique_name}"

    sellable_bool = is_sellable.lower() in ("1", "true", "yes")

    movement = crud.record_stock_movement(
        db=db,
        product_id=product_id,
        movement_type=movement_type,
        quantity=quantity,
        unit_price=Decimal(str(unit_price)),
        reference_type=reference_type,
        reference_id=reference_id,
        is_sellable=sellable_bool,
        bill_number=bill_number,
        supplier_name=supplier_name,
        bill_file_path=saved_file_path,
        reason=reason,
    )
    return {"message": "Stock movement recorded", "id": movement.id}