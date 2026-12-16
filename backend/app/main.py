import json
from typing import List, Optional

from fastapi.encoders import jsonable_encoder
import sentry_sdk
import os
import sys
from fastapi import (
    FastAPI,
    HTTPException,
    Depends,
    Query,
    status,
    APIRouter,
    UploadFile,
    File,
    Form,
    Request,
)

from sqlmodel import select, desc
from decimal import Decimal
from datetime import datetime
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware
from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.core.config import settings
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app import crud
from app.api.main import api_router
from app.core.security import SecurityService
from app.core.refrenceNumber import (
    generate_invoice_ref,
    get_current_financial_year,
    generate_quotation_ref,
    generate_project_id,
    generate_job_id,
    generate_training_id
)
from app.models import BillStatusStatusUpdate, ClientVaultCreate, ProductHsnResponse, ProductReturnRequest, ProductUpdate, QuotationStatusUpdate, StatusUpdate, UserCreate, VendorPaymentCreate
from app.models import (
    Quotation,
    QuotationProduct,
    QuotationCreateRequest,
    QuotationReadWithProducts,
)
from fastapi.encoders import jsonable_encoder
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from app.models import QuotationEmailRequest, TempCredentialsEmailRequest
from app.utils import send_quotation_email
from app.utils import send_temporary_credentials_email as send_email_util
from app.utils import send_taining_email
import base64
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    KeepTogether,
    Image,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from fastapi import HTTPException, status as http_status
from app.models import (
    ServiceRequest,
    AssignEngineerRequest,
    StatusUpdateRequest,
    ViewTicketRequest,
    BillTaxReportSummary,
    AcceptProjectRequest,
    Notification,
    UpdatePassword,
    EmployeeUpdatePermissions,
    ProjectCreate,
    ProjectUpdate,
    ProjectPublic,
    ProjectPublicWithDetails,
    ProjectEmployeeCreate,
    ProjectExpenseCreate,
    ProjectImageCreate,
    ProjectFullDetailsPublic,
    EmployeeData,
    UserWithEmployeeDataPublic,
    EmployeeDataCreate,
    QuotationRequestStatusUpdate,
    UserRead,
    UpdateUser,
    ProjectExpensePublic,
    ProjectExpenseBase,
    ProjectFollowup,
    ProjectExpense,
    ProjectEmployeePublic,
    ProjectEmployeeBase,
    ProjectEmployee,
    ProjectImagePublic,
    ProjectImageBase,
    ProjectImage,
    ProjectDocumentPublic,
    ProjectDocumentBase,
    ProjectDocument,
    ProjectPaymentPublic,
    ProjectPaymentBase,
    ProjectPayment,
    ProjectFollowupPublic,
    ProjectFollowupBase,
    ProjectPaymentCreate,
    ProjectRoundupUpdate,
    ProjectDocumentCreate,
    ProjectFollowupCreate,
    ProjectStatusUpdate,
    ProjectResponseWrapper,
    BillFullResponse,
    Bill,
    PaymentCreate,
    PaymentResponse,
    EmployeeFullDetailResponse,
    EmployeeDataUpdate,
    UserUpdate,
    UserStatusUpdate,
    JobRead,
    JobCreate,
    JobUpdate,
    TokenRefreshRequest,
    TokenResponse,
    BillStatusUpdate,
    BillRead,
    JobRequestResponse,
    JobRequestStatusUpdate,
    TrainingResponse,
    TrainingRequestResponse,
    TrainingRequestStatusUpdate,
    TrainingRequestCreate,
    TrainingUpdate,
    TrainingCreate,
    TrainingStatusUpdate,
    MetricCard,
    MonthlyStat,
    ProjectHealth,
    QuickLead,
    HrStats,
    PipelineHealth,
    ClientFinancialOverview,
    ContactForm,
    TrainingInvitationEmailRequest,
    StockCreate,
    StockUpdate,
    StockStatusUpdate,
    StockResponse,
    AssetCreate,
    AssetUpdate,
    AssetStatusUpdate,
    AssetResponse,
    AccountsOverviewMetrics,
    BankAccountCreate,
    BankAccountRead,
    GeneralExpenseCreate,
    GeneralExpenseRead,
    UnifiedTransactionRead,
    UnlockRequest,
    User,
    EmployeeProjectDetailsOut,
    DashboardSummaryOut,
    TodayFollowUpOut,
    Project, 
    ProjectCommission,
    ReplyCreateRequest,
    NoteCreateSchema,
    StatusUpdateSchema,
    AssignRequestSchema,
    ViewServiceRequestSchema,
    ProductCreate
)
import uuid
import shutil
import aiofiles
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, status
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # Runs table creation on startup
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    generate_unique_id_function=custom_generate_unique_id,
)

# Set all CORS enabled origins
if settings.all_cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.all_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router, prefix=settings.API_V1_STR)

# Configuration (In production, load these from environment variables!)
AES_KEY_HEX = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
JWT_SECRET = "JHNpM79iZGTFjX44PurXSD2DIlP2A6y5GuHifd5RcUy"

# Instantiate the service
security = SecurityService(aes_key_hex=AES_KEY_HEX, jwt_secret=JWT_SECRET)


# Strict schema definition matching your frontend request body payload
class LoginPayload(BaseModel):
    formData: dict


# ==========================================
# AUTH
# ==========================================


@app.post("/login", tags=["login"])
async def login_route(payload: dict, db: SessionDep):
    decrypted_data = security.decrypt_form_data(payload)
    if not decrypted_data:
        raise HTTPException(
            status_code=400,
            detail="Security verification failed. Invalid encryption envelope.",
        )

    email = decrypted_data.get("email")
    password = decrypted_data.get("password")
    user = crud.authenticate(session=db, email=email, password=password)

    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = security.generate_token(user_id=str(user.id), email=user.email)

    if hasattr(security, "generate_refresh_token"):
        refresh_token = security.generate_refresh_token(
            user_id=str(user.id), email=user.email
        )
    else:
        refresh_token = security.generate_token(user_id=str(user.id), email=user.email)

    crud.create_user_session(session=db, user_id=user.id, refresh_token=refresh_token)

    raw_user_data = {
        "id": user.id,
        "email": user.email,
        "name": getattr(user, "name", None),
        "role": user.role,
        "client_employee_id": getattr(user, "client_employee_id", None),
        "profile_avatar": getattr(user, "profile_avatar", None),
        "allowed_modules": getattr(user, "allowed_modules", []) or [],  # <-- Included here
    }
    encrypted_user_data = security.encrypt_form_data(raw_user_data)
    if not encrypted_user_data:
        raise HTTPException(status_code=500, detail="Outbound encryption failed")

    return {
        "status": 200,
        "message": "Login successful",
        "token": token,
        "refresh_token": refresh_token,
        "data": encrypted_user_data,
    }


# ==========================================
# USERS
# ==========================================

# Create uploads directory


def save_uploaded_file(file: Optional[UploadFile], folder: str, path: str) -> Optional[str]:
    if not file or not file.filename:
        return None

    upload_dir = os.path.join(path, folder)
    os.makedirs(upload_dir, exist_ok=True)

    file_extension = os.path.splitext(file.filename)[1]
    unique_filename = f"{uuid.uuid4().hex}{file_extension}"
    file_path = os.path.join(upload_dir, unique_filename)

    # Read binary stream directly
    with open(file_path, "wb") as f:
        f.write(file.file.read())

    return file_path.replace("\\", "/")


import json

@app.post("/create_user", tags=["create-user"])
async def create_user_route(
    db: SessionDep,
    current_user: CurrentUser,
    # Common Fields
    role: str = Form(...),
    name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    address: str = Form(...),
    pincode: str = Form(...),
    district: str = Form(...),
    state: str = Form(...),
    organisation_name: Optional[str] = Form("NA"),
    password: str = Form(...),
    gstin: Optional[str] = Form("NA"),
    allowed_modules: Optional[str] = Form("[]"),  # <-- Accept JSON string from FormData
    # Employee-only Bank Details
    bankname: Optional[str] = Form(None),
    account_name: Optional[str] = Form(None),
    ifsecode: Optional[str] = Form(None),
    account_number: Optional[str] = Form(None),
    # Employee-only Documents
    aadhar_card: Optional[UploadFile] = File(None),
    pan_card: Optional[UploadFile] = File(None),
    dl: Optional[UploadFile] = File(None),
    profilePic: Optional[UploadFile] = File(None),
    designation: Optional[str] = Form(None),
):
    # Parse permissions list safely
    try:
        parsed_modules = json.loads(allowed_modules) if allowed_modules else []
    except Exception:
        parsed_modules = []

    # 1. Check duplicate user
    existing_user = crud.get_user_by_email_and_role(session=db, email=email, role=role)
    if existing_user:
        raise HTTPException(
            status_code=400, detail=f"A {role} with this email already exists."
        )

    if role == "employee":
        next_emp_id = crud.generate_next_employee_id(
            session=db, prefix="EMP", padding=4
        )
    elif role == "client":
        next_emp_id = crud.generate_next_employee_id(
            session=db, prefix="CLI", padding=4
        )
    else:
        next_emp_id = None

    # 3. Handle Employee Creation
    if role == "employee":
        aadhar_path = save_uploaded_file(aadhar_card, "aadhar", "uploads/employee")
        pan_path = save_uploaded_file(pan_card, "pan", "uploads/employee")
        dl_path = save_uploaded_file(dl, "dl", "uploads/employee")
        profilePic = save_uploaded_file(profilePic, "profilePic", "uploads/employee")

        aadhar_file_url = f"{settings.BASE_URL}/{aadhar_path}"
        pan_file_url = f"{settings.BASE_URL}/{pan_path}"
        dl_file_url = f"{settings.BASE_URL}/{dl_path}"
        profilePic_file_url = f"{settings.BASE_URL}/{profilePic}"

        # Create Primary User with allowed_modules
        user_in = UserCreate(
            name=name,
            email=email,
            phone=phone,
            role=role,
            address=address,
            client_employee_id=next_emp_id,
            pincode=pincode,
            district=district,
            state=state,
            password=password,
            organisation_name="NA",
            terms_and_condition=True,
            profile_avatar=profilePic_file_url,
            gstin=gstin,
            allowed_modules=parsed_modules,  # <-- Pass allowed_modules
        )
        new_user = crud.create_user(session=db, user_create=user_in)

        # Create Secondary Employee Data
        data_in = EmployeeDataCreate(
            client_employee_id=next_emp_id,
            aadhar_file_url=aadhar_file_url,
            pancard_file_url=pan_file_url,
            dl_file_url=dl_file_url,
            bank_name=bankname,
            account_name=account_name,
            ifsc_code=ifsecode,
            account_number=account_number,
            designation=designation,
        )

        try:
            crud.create_employee_full(db=db, data_in=data_in)
        except Exception as e:
            db.delete(new_user)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to record employee data: {str(e)}",
            )

        return {"status": 200, "message": "User created successfully"}

    if role == "client":
        user_in = UserCreate(
            name=name,
            email=email,
            phone=phone,
            role=role,
            address=address,
            client_employee_id=next_emp_id,
            pincode=pincode,
            district=district,
            state=state,
            password=password,
            organisation_name=organisation_name,
            terms_and_condition=True,
            gstin=gstin,
            allowed_modules=[],
        )

        try:
            new_user = crud.create_user(session=db, user_create=user_in)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to record client data: {str(e)}",
            )

        return {"status": 200, "message": "User created successfully"}

    return {"status": 400, "message": "Invalid role specified"}

@app.patch(
    "/api/admin/employees/{client_employee_id}/permissions",
    tags=["Employees"],
    status_code=status.HTTP_200_OK,
)
def update_employee_permissions(
    client_employee_id: str,
    payload: EmployeeUpdatePermissions,
    db: SessionDep,
):
    db_user = crud.get_user_by_client_employee_id(session=db, client_employee_id=client_employee_id)
    if not db_user:
        raise HTTPException(status_code=404, detail="Employee not found")

    # Update permissions
    db_user.allowed_modules = payload.allowed_modules
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    user_dict = jsonable_encoder(db_user)
    user_dict.pop("password", None)

    encrypted_data = security.encrypt_form_data(user_dict)
    return {
        "status": 200,
        "message": "Permissions updated successfully",
        "data": encrypted_data,
    }

@app.patch(
    "/update_user/{client_employee_id}/status",
    response_model=dict,
    tags=["user"],
)
def update_employee_active_status(
    client_employee_id: str, status_data: UserStatusUpdate, db: SessionDep
):
    # 1. Update user status in DB
    updated_user = crud.update_user_status(
        db, client_employee_id, is_active=status_data.is_active
    )

    if not updated_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee with client_employee_id '{client_employee_id}' not found.",
        )

    # 2. Prepare payload
    payload = {
        "client_employee_id": updated_user.client_employee_id,
        "is_active": updated_user.is_active,
    }

    # 3. Encrypt output
    json_safe_data = jsonable_encoder(payload)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 4. Return envelope
    return {
        "status": 200,
        "message": f"Employee status updated to {'active' if updated_user.is_active else 'inactive'} successfully",
        "data": encrypted_payload,
    }


@app.put("/update_employee/{client_employee_id}", tags=["update-user"])
async def update_employee_route(
    client_employee_id: str,
    db: SessionDep,
    current_user: CurrentUser,
    # Optional Common Fields
    name: Optional[str] = Form(None),
    email: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    address: Optional[str] = Form(None),
    pincode: Optional[str] = Form(None),
    district: Optional[str] = Form(None),
    state: Optional[str] = Form(None),
    organisation_name: Optional[str] = Form(None),
    gstin: Optional[str] = Form(None),
    allowed_modules: Optional[str] = Form(None),  # <-- 1. Accept JSON string from FormData
    # Optional Employee-only Bank Details
    bankname: Optional[str] = Form(None),
    account_name: Optional[str] = Form(None),
    ifsecode: Optional[str] = Form(None),
    account_number: Optional[str] = Form(None),
    # Optional Employee-only Documents
    aadhar_card: Optional[UploadFile] = File(None),
    pan_card: Optional[UploadFile] = File(None),
    dl: Optional[UploadFile] = File(None),
    profilePic: Optional[UploadFile] = File(None),
    designation: Optional[str] = Form(None),
):
    # 2. Verify existing employee
    existing_user = crud.get_user_by_client_employee_id(
        session=db, client_employee_id=client_employee_id
    )
    if not existing_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee with ID '{client_employee_id}' not found.",
        )

    # 3. Check email uniqueness if email is being updated
    if email and email != existing_user.email:
        duplicate_check = crud.get_user_by_email_and_role(
            session=db, email=email, role=existing_user.role
        )
        if duplicate_check:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Email '{email}' is already in use by another user.",
            )

    # 4. Parse permissions JSON string
    parsed_modules = None
    if allowed_modules is not None:
        try:
            parsed_modules = json.loads(allowed_modules)
        except Exception:
            parsed_modules = []

    # 5. Handle File Uploads (Only replace if a new file is uploaded)
    profile_pic_url = None
    if profilePic and profilePic.filename:
        pic_path = save_uploaded_file(profilePic, "profilePic", "uploads/employee")
        profile_pic_url = f"{settings.BASE_URL}/{pic_path}"

    aadhar_file_url = None
    if aadhar_card and aadhar_card.filename:
        path = save_uploaded_file(aadhar_card, "aadhar", "uploads/employee")
        aadhar_file_url = f"{settings.BASE_URL}/{path}"

    pan_file_url = None
    if pan_card and pan_card.filename:
        path = save_uploaded_file(pan_card, "pan", "uploads/employee")
        pan_file_url = f"{settings.BASE_URL}/{path}"

    dl_file_url = None
    if dl and dl.filename:
        path = save_uploaded_file(dl, "dl", "uploads/employee")
        dl_file_url = f"{settings.BASE_URL}/{path}"

    # 6. Construct update DTOs
    user_update_data = UserUpdate(
        name=name,
        email=email,
        phone=phone,
        address=address,
        pincode=pincode,
        district=district,
        state=state,
        organisation_name=organisation_name,
        gstin=gstin,
        profile_avatar=profile_pic_url,
        allowed_modules=parsed_modules,  # <-- Passed to UserUpdate
    )

    emp_update_data = EmployeeDataUpdate(
        bank_name=bankname,
        account_name=account_name,
        ifsc_code=ifsecode,
        account_number=account_number,
        aadhar_file_url=aadhar_file_url,
        pancard_file_url=pan_file_url,
        dl_file_url=dl_file_url,
        designation=designation,
    )

    # 7. Execute DB update
    try:
        updated_result = crud.update_employee_full(
            db=db,
            client_employee_id=client_employee_id,
            user_update=user_update_data,
            employee_update=emp_update_data,
        )
        return {
            "status": 200,
            "message": "Employee details updated successfully",
            "data": updated_result,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update employee: {str(e)}",
        )


@app.get("/getUsers", tags=["users"])
async def get_users_route(
    db: SessionDep,
    # current_user: CurrentUser,
    user_type: Optional[str] = Query(
        default=None, description="Filter users by type/role"
    ),  # <-- NEW PARAMETER
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    # 1. Role verification (Admins/Superadmins only)
    # if current_user.role not in ("admin", "superadmin"):
    #     raise HTTPException(
    #         status_code=status.HTTP_403_FORBIDDEN,
    #         detail="Not enough permissions to access user records."+current_user.role
    #     )

    # 2. Query users from DB
    users = crud.get_users(session=db, user_type=user_type, skip=skip, limit=limit)

    # 3. Serialize user objects into dictionaries (excluding sensitive fields)
    raw_users_list = []
    for user in users:
        raw_users_list.append(
            {
                "id": str(user.id),
                "client_employee_id": getattr(user, "client_employee_id", None),
                "name": getattr(user, "name", None),
                "email": user.email,
                "phone": getattr(user, "phone", None),
                "role": user.role,
                "is_active": getattr(user, "is_active", True),
                "district": getattr(user, "district", None),
                "state": getattr(user, "state", None),
                "address": getattr(user, "address", None),
                "pincode": getattr(user, "pincode", None),
                "created_at": str(getattr(user, "created_at", "")),
                "organisation_name": str(getattr(user, "organisation_name", "")),
                "gstin": str(getattr(user, "gstin", "")),
            }
        )

    # 4. Encrypt outbound list for Angular
    encrypted_data = security.encrypt_form_data({"users": raw_users_list})
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 5. Return response envelope
    return {
        "status": 200,
        "message": "Users retrieved successfully",
        "count": len(raw_users_list),
        "data": encrypted_data,
    }


@app.get(
    "/usersbyid/{client_employee_id}",
    tags=["Users"],
    status_code=status.HTTP_200_OK,
)
def read_user_by_employee_id(
    client_employee_id: str,
    db: SessionDep,
):
    user = crud.get_user_by_client_employee_id(
        session=db, client_employee_id=client_employee_id
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with client_employee_id '{client_employee_id}' not found.",
        )

    # 1. Convert user model to dictionary excluding sensitive columns
    user_dict = user.model_dump(exclude={"password"})

    # 2. Attach employee_data if user is an employee
    if getattr(user, "role", "").lower() == "employee":
        if user.employee_data:
            user_dict["employee_data"] = user.employee_data.model_dump()
        else:
            user_dict["employee_data"] = None

    # 3. Encrypt outbound payload
    encrypted_data = security.encrypt_form_data(jsonable_encoder(user_dict))

    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {"status": 200, "message": "Record Fetched", "data": encrypted_data}


@app.patch(
    "/updateusersbyid/{client_employee_id}",
    tags=["Users"],
    status_code=status.HTTP_200_OK,
)
def update_user_by_employee_id(
    client_employee_id: str,
    payload: UpdateUser,
    db: SessionDep,
):
    updated_user = crud.update_user_by_client_employee_id(
        session=db, client_employee_id=client_employee_id, user_update=payload
    )
    user_dict = jsonable_encoder(updated_user)
    encrypted_data = security.encrypt_form_data(user_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "User updated successfully.",
        "data": encrypted_data,
    }

@app.patch(
    "/changepassword/{client_employee_id}",
    tags=["Users"],
    status_code=status.HTTP_200_OK,
)
def change_user_password(
    client_employee_id: str,
    payload: UpdatePassword,
    db: SessionDep,
):
    # 1. Authenticate using the email and current password from payload
    user = crud.authenticate(
        session=db,
        email=payload.email,
        password=payload.current_password,
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid email or current password.",
        )

    # Optional: Verify the authenticated user matches the client_employee_id in URL
    if user.client_employee_id != client_employee_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this user account.",
        )

    # 2. Update to new password
    updated_user = crud.update_password(
        session=db,
        db_user=user,
        new_password=payload.new_password,
    )

    # 3. Prepare response and encrypt
    user_dict = jsonable_encoder(updated_user)
    user_dict.pop("password", None)

    encrypted_data = security.encrypt_form_data(user_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Password changed successfully.",
        "data": encrypted_data,
    }


# 3. Upload Profile Image / Avatar
@app.post(
    "/uploadavatar/{client_employee_id}",
    tags=["Users"],
    status_code=status.HTTP_200_OK,
)
async def upload_avatar(
    client_employee_id: str,
    db: SessionDep,
    file: UploadFile = File(...),
):
    
    
    avatar_url =  save_uploaded_file(file, "", "uploads/avatars")
    avatar_url = f"{settings.BASE_URL}/{avatar_url}"

    updated_user = crud.update_profile_avatar(
        session=db,
        client_employee_id=client_employee_id,
        avatar_relative_path=avatar_url,
    )

    user_dict = jsonable_encoder(updated_user)
    user_dict.pop("password", None)
    
    encrypted_data = security.encrypt_form_data(user_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Avatar updated successfully.",
        "data": encrypted_data,
    }

class EncryptedFormEnvelope(BaseModel):
    formData: dict


@app.post(
    "/add_vault",
    tags=["Vault"],
    status_code=status.HTTP_201_CREATED,
)
def add_client_vault_route(
    payload: ClientVaultCreate,
    db: SessionDep,
    current_user: CurrentUser,
):
    new_vault = crud.create_client_vault(
        session=db,
        vault_in=payload,
        created_by=current_user.id,
    )

    vault_dict = jsonable_encoder(new_vault)
    encrypted_data = security.encrypt_form_data(vault_dict)

    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 201,
        "message": "Vault credentials added successfully.",
        "data": encrypted_data,
    }


@app.get(
    "/get_vault/{client_employee_id}",
    tags=["Vault"],
    status_code=status.HTTP_200_OK,
)
def get_client_vaults_route(
    client_employee_id: str,
    db: SessionDep,
    current_user: CurrentUser,
):
    vaults = crud.get_vaults_by_client_employee_id(
        session=db,
        client_employee_id=client_employee_id,
    )

    vaults_list = jsonable_encoder(vaults)
    encrypted_data = security.encrypt_form_data({"vaults": vaults_list})

    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Vault credentials fetched successfully.",
        "count": len(vaults_list),
        "data": encrypted_data,
    }

@app.delete(
    "/delete_vault/{vault_id}",
    tags=["Vault"],
    status_code=status.HTTP_200_OK,
)
def delete_client_vault_route(
    vault_id: int,
    db: SessionDep,
    current_user: CurrentUser,
):
    crud.delete_client_vault(session=db, vault_id=vault_id)

    return {
        "status": 200,
        "message": "Vault entry deleted successfully.",
    }

# ==========================================
# QUOTATIONS
# ==========================================


@app.get("/nextref", tags=["Quotations"])
def preview_next_reference_number(db: SessionDep):
    """
    Endpoint for Angular to fetch the next preview reference number.
    """
    next_ref = generate_quotation_ref(db)

    encrypted_data = security.encrypt_form_data(next_ref)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {"status": 200, "message": "Refrence Fetched", "data": encrypted_data}


@app.post(
    "/createquotations",
    tags=["quotations"],
    status_code=status.HTTP_201_CREATED,
)
def create_quotation_route(
    payload: EncryptedFormEnvelope,
    db: SessionDep,  # or session: Session = Depends(get_session)
):
    try:
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        if not decrypted_data:
            raise HTTPException(
                status_code=400,
                detail="Security verification failed. Invalid encryption envelope.",
            )
        quotation_in = QuotationCreateRequest(**decrypted_data)
        quotation = crud.create_quotation(session=db, quotation_in=quotation_in)
        return {"success": 200, "message": "Quotation created successfully"}
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to create quotation: {str(e)}",
        )


@app.get("/quotations", tags=["quotations"])
def get_all_quotations_route(
    db: SessionDep,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    quotations = crud.get_all_quotations(session=db, skip=skip, limit=limit)
    quotations_dict = jsonable_encoder(quotations)
    # 4. Encrypt outbound list for Angular
    encrypted_data = security.encrypt_form_data(quotations_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 5. Return response envelope
    return {
        "status": 200,
        "message": "Users retrieved successfully",
        "count": len(quotations),
        "data": encrypted_data,
    }
    return quotations


@app.get(
    "/quotations/status/{status_name}",
    response_model=dict,
    tags=["Quotations"],
    summary="Get quotations filtered by status",
)
def get_quotations_by_status_route(
    status_name: str,
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
):
    """
    Retrieves all quotations matching the specified status (e.g., Accepted, Pending, Billed).
    """
    quotations = crud.get_quotations_by_status(
        session=session, status=status_name, skip=skip, limit=limit
    )

    # Convert to JSON-compatible data & encrypt outbound payload
    json_safe_data = jsonable_encoder(quotations)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    return {
        "status": 200,
        "message": f"Quotations with status '{status_name}' fetched successfully",
        "data": encrypted_payload,
    }


@app.post("/quotations/{ref_no:path}", tags=["quotations"])
def get_quotation_by_ref_route(ref_no: str, db: SessionDep):
    # Unpack quotation and explicitly loaded products list
    quotation, db_products = crud.get_quotation_by_ref_number(session=db, ref_no=ref_no)

    if not quotation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Quotation with reference '{ref_no}' was not found.",
        )

    # 1. Map products (without sensitive markup/pricing if desired)
    products_list = []
    for p in db_products:
        products_list.append(
            {
                "id": getattr(p, "id", None),
                "quotation_reference_number": getattr(p, "quotation_reference_number", ""),
                "product_name": getattr(p, "product_name", ""),
                "unit": getattr(p, "unit", ""),
                "quantity": getattr(p, "quantity", 0),
                "unit_price": float(getattr(p, "price", 0.0)),
                "total_price": float(getattr(p, "total", 0.0)),
                "gst": float(getattr(p, "gst", 0.0)),
                "product_id": getattr(p, "product_id", None),
            }
        )

    # 2. Fetch Commissions associated with this quotation/project
    commissions_list = []
    quot_ref = getattr(quotation, "quotation_reference_number", ref_no)
    db_project = db.exec(
        select(Project).where(Project.quotation_reference_number == quot_ref)
    ).first()

    if db_project:
        db_commissions = db.exec(
            select(ProjectCommission).where(ProjectCommission.project_id == db_project.id)
        ).all()
        for c in db_commissions:
            commissions_list.append(
                {
                    "id": c.id,
                    "commission_name": c.commission_name,
                    "commission_amount": float(c.commission_amount or 0.0),
                }
            )

    # 3. Date formatting helper
    def format_date(val):
        if not val:
            return ""
        if hasattr(val, "isoformat"):
            return val.isoformat()
        return str(val)

    # 4. Construct response dictionary
    raw_payload = {
        "id": getattr(quotation, "id", None),
        "quotation_reference_number": getattr(quotation, "quotation_reference_number", ""),
        "client_employee_id": getattr(quotation, "client_employee_id", None),
        "additional_offer": getattr(quotation, "additional_offer", None),
        "created_at": format_date(getattr(quotation, "created_at", None)),
        "quotation_date": format_date(getattr(quotation, "quotation_date", None)),
        "url_call": getattr(quotation, "url_call", ref_no),
        "quotation_for": getattr(quotation, "quotation_for", ref_no),
        "quotation_status": getattr(quotation, "quotation_status", ref_no),
        "products": products_list,
        "commissions": commissions_list,
    }

    encrypted_data = security.encrypt_form_data(raw_payload)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Quotation retrieved successfully",
        "data": encrypted_data,
    }


@app.put(
    "/quotations_update/{ref_no:path}",
    tags=["quotations"],
    status_code=status.HTTP_201_CREATED,
)
def update_quotation_route(
    ref_no: str,
    db: SessionDep,
    payload: EncryptedFormEnvelope,
):

    try:
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        if not decrypted_data:
            raise HTTPException(
                status_code=400,
                detail="Security verification failed. Invalid encryption envelope.",
            )
        payload = QuotationCreateRequest.model_validate(decrypted_data)
        update_quotation = crud.update_quotation_by_ref_number(
            session=db, ref_no=ref_no, payload=payload
        )
        if not update_quotation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quotation with reference number '{ref_no}' was not found.",
            )
        return {"success": 200, "message": "Quotation updated successfully"}
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to create quotation: {str(e)}",
        )


def update_quotation_status_route(
    ref_no: str,
    db: SessionDep,
    payload: EncryptedFormEnvelope,
):
    try:
        # 1. Decrypt incoming envelope
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        if not decrypted_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Security verification failed. Invalid encryption envelope.",
            )

        # 2. Validate payload schema
        status_data = QuotationStatusUpdate.model_validate(decrypted_data)

        # 3. Perform atomic status update in DB
        updated_quotation = crud.update_quotation_status(
            session=db,
            ref_no=ref_no,
            new_status=status_data.status,
        )

        if not updated_quotation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quotation with reference '{ref_no}' was not found.",
            )

        return {
            "status": 200,
            "message": f"Quotation status updated to '{status_data.status}' successfully.",
            "data": {
                "quotation_reference_number": updated_quotation.quotation_reference_number,
                "status": updated_quotation.quotation_status,
            },
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to update quotation status: {str(e)}",
        )


@app.patch(
    "/quotations_status_update/{ref_no:path}",
    tags=["Quotations"],
    status_code=status.HTTP_200_OK,
    summary="Update only the status of a quotation",
)
def update_quotation_status_route(
    ref_no: str,
    db: SessionDep,
    payload: EncryptedFormEnvelope,
):
    try:
        # 1. Decrypt incoming envelope
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        if not decrypted_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Security verification failed. Invalid encryption envelope.",
            )

        # 2. Validate payload
        status_data = QuotationStatusUpdate.model_validate(decrypted_data)

        # 3. Perform update in DB using status_data.quotation_status
        updated_quotation = crud.update_quotation_status(
            session=db,
            ref_no=ref_no,
            new_status=status_data.quotation_status,  # ✅ Corrected key
        )

        if not updated_quotation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quotation with reference '{ref_no}' was not found.",
            )

        return {
            "status": 200,
            "message": f"Quotation status updated to '{status_data.quotation_status}' successfully.",
            "data": {
                "quotation_reference_number": updated_quotation.quotation_reference_number,
                "status": updated_quotation.quotation_status,
            },
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to update quotation status: {str(e)}",
        )


@app.get("/contact-form", tags=["contact-form"])
def get_all_contact_form(
    db: SessionDep,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    contactform = crud.get_contact_form(session=db, skip=skip, limit=limit)
    contactform_dict = jsonable_encoder(contactform)
    # 4. Encrypt outbound list for Angular
    encrypted_data = security.encrypt_form_data(contactform_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 5. Return response envelope
    return {
        "status": 200,
        "message": "Form Data retrieved successfully",
        "count": len(contactform),
        "data": encrypted_data,
    }
    return contactform

@app.delete("/contact-form/{form_id}", status_code=status.HTTP_200_OK,tags=["Contact Forms"],)
def delete_contact_form_endpoint(form_id: int, session: SessionDep):
    """Deletes a contact form by ID."""
    contact_form = crud.get_contact_form_by_id(session=session, form_id=form_id)

    if not contact_form:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Contact form with ID {form_id} not found",
        )

    crud.delete_contact_form(session=session, db_form=contact_form)
    return {
        "success": True,
        "message": f"Contact form with ID {form_id} deleted successfully",
    }

@app.get(
    "/contact-forms/{form_id}",
    response_model=ContactForm,
    status_code=status.HTTP_200_OK,
    tags=["Contact Forms"],
    summary="Get contact form by ID",
)
def read_contact_form_by_id(form_id: int, session: SessionDep):
    """
    Retrieves a single contact form submission by its primary key ID.
    Raises 404 if the record does not exist.
    """
    contact_form = crud.get_contact_form_by_id(session=session, form_id=form_id)

    if not contact_form:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Contact form with ID {form_id} not found.",
        )

    return contact_form

@app.get("/quotation-request", tags=["quotation-request"])
def get_all_quotations_request(
    db: SessionDep,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    contactform = crud.get_quotation_request(session=db, skip=skip, limit=limit)
    contactform_dict = jsonable_encoder(contactform)
    # 4. Encrypt outbound list for Angular
    encrypted_data = security.encrypt_form_data(contactform_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 5. Return response envelope
    return {
        "status": 200,
        "message": "Quotation Request retrieved successfully",
        "count": len(contactform),
        "data": encrypted_data,
    }
    return contactform


@app.get("/quotation-request/{request_id}", tags=["quotation-request"])
def get_quotation_request_by_id_route(request_id: int, db: SessionDep):
    # 1. Fetch single quotation request from CRUD
    quotation_request = crud.get_quotation_request_by_id(
        session=db, request_id=request_id
    )

    if not quotation_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Quotation request with ID {request_id} not found.",
        )

    # 2. Encode to JSON-compatible dictionary
    quotation_request_dict = jsonable_encoder(quotation_request)

    # 3. Encrypt outbound data for Angular
    encrypted_data = security.encrypt_form_data(quotation_request_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 4. Return response envelope
    return {
        "status": 200,
        "message": "Quotation Request retrieved successfully",
        "data": encrypted_data,
    }


@app.patch(
    "/quotationupdate/{quote_id}",
    tags=["quotation-request"],
    status_code=status.HTTP_200_OK,
)
def update_quotation_status_route(
    quote_id: int,
    payload: QuotationRequestStatusUpdate,
    db: SessionDep,
):
    # 1. Update quotation in DB safely
    updated_quote = crud.update_quotation_status_and_admin(
        session=db, quote_id=quote_id, update_data=payload
    )

    # 2. Encode to dict
    quote_dict = jsonable_encoder(updated_quote)

    # 3. Encrypt for Angular frontend
    encrypted_data = security.encrypt_form_data(quote_dict)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Quotation request updated successfully.",
        "data": encrypted_data,
    }


PDF_STORAGE_DIR = "quotations"
os.makedirs(PDF_STORAGE_DIR, exist_ok=True)


@app.post("/send-mail", tags=["quotations"])
def send_quotation_mail(payload: QuotationEmailRequest):
    try:
        send_quotation_email(
            email_to=payload.client_email,
            client_name=payload.client_name,
            ref_no=payload.ref_no,
            grand_total=payload.grand_total,
            download_link=payload.download_link,
        )
        return {"message": "Quotation email sent successfully!"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/sendLoginCredentials", tags=["quotations"])
def send_temporary_credentials_endpoint(payload: TempCredentialsEmailRequest):
    try:
        # Call the utility function using the alias
        send_email_util(
            email=payload.email,
            name=payload.name,
            temp_password=payload.temp_password,
            login_link=payload.login_link,
        )
        return {"message": "Mail sent successfully!"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# Whatsapp PDF Generation and Send on whatsapp
# =========================================================================

PDF_STORAGE_DIR = "quotations"


def build_quotation_pdf_file(
    data: dict,
    file_path: str,
    company_logo_b64: str = None,
    second_logo_b64: str = None,
    stamp_b64: str = None,
):
    # 14mm Margins
    margin_pt = 14 * 2.83465
    companyLogoBase64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAjIAAAG8CAYAAADEnk9sAAAQAElEQVR4Aex9B4BeVZX/79xXvjotlYTQQUREEFCxy9q7gmDFtS2u+qfb66CIYhfLiq666lo2rrqKogIaLDSJ9IT03jOZPl977937/533zTeZhISSBJJJ3sv9vXN7Obec886dmRhkT8aBjAMZBzIOZBzIOJBxYIJyIFNkJujEZd3OOJBxIOPAROaAc06amO25OXN8N3dukGK8vxWndN680CnUr3lms5zrNs4pdY+iLJvIXN8/+55N/v45r9moMg5kHMg4sFc5kCopqmzMvSpw82aH7qbZBTf3qg73y89PW/eF9xz2z/e+4ti7LnnJSfMu+s5p83/9mecv+PH7X7T4B+97wX2/+uQL5v7wopfM/d75r7z9OxeccfdVF51517cuOOP2r5x71o3fOPesm390yavu/eUnX7jo7995zoKL5j5r3gX//aw73/Oy0+b+v5eccNcFZx277guXHOZ+942D3N9+3JW2qUpPqvC0FCcne5UxWeN7nAOZIrPHWZpVmHEg40DGgT3HgYlQk1OF5Zorc+66qzoqs7908D2fOue4v533gqct+Mf3XzL/Rz997byvfPZf5/3npe9c9M2vXrjqj//14WjBny+d1rvw8imbFl7R2bP0c12bF325Y9OSL7b3LP5C5+aFX5q8cdFXuzYv/uakjQv/o3PTfaQL/mPS5oXfmLJl8Tembl70jUk9i7/RtWnR19rXLvp6+/pFX5vet/Krs4Y2fIllroju/uula3/z0w/O/86XL7jjW1e8486ffORN/3jn9Wfe/K5nvvTm81/wrH9c8vInLPvC2w9zv/pypyo682ZTyWL/JwKfsz7umAOZIrNjvmSxGQcyDmQcyDiwAw64Od2++/738+67V7S5H1x28MhXzz/lrr985xW3/eJnb7/tR9+6ZN0Nsz/qL7n9U0c0Nn2uuGnR59t7l32+Y2TtFe1Dqy8rDqz6YNi7/N2l4bVv6qhvflV7MvD8tnjwaeV4+Nj2ePiYjqTy2M545NgptnrYNFebOsOvd8306l0HkR5kGh3TUeuYYitTO5Khw9riweOmSN/xk5JNx7fX153aXl33vLbqqle0Da94Y/vAin9v71vyvslDqy6bPrL2C4fWNnzliLj3y0cmmz4/ZWDx5ZU7ruu+7zf/ecmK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"
    secondLogoBase64 = "data:image/png;base64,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"
    stampBase64 = "data:image/png;base64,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QnlwUCPVY04a2fzYY8/ufMTxZzU9Dep3+OEjIxMefHn3556uPPOZR544+z8PvTTkqKNOKzr++L+VzVv4VX+N0DMKmcJpqqL/ORYrOpkS7XyeZ6PeeeyNEz/7/OM/FxcXnV5VVX0U52iwZTn9dSNyYjQW+/uTkyqvfvrZ58asXrjkJEzxgVEz2stn/qBkIn66rppX5m33n2/+d+rfX3rm1SsqH3/iHw8//uhVDz488ax7733moN577L/HoUefvOsxJ5zZFurV5oFHn9tl2vszu02f/n7/Z194dv9nX/y/3bv22qf9cced2/rYE87u/MwL9+717EtPHP/kMxP/8uhTr5zy1PN37T/pudcG9tv74K4THxvfzyv459ZVr736uUee/9tLr447+sEHn+3z3kdz+syeO7vCjMYvwpxdtbp69TWvvf7Chfc/9OzR77wzc8AuPQf1bdKye6+efYfs8uc/n7vrn/88sqPUN2TYMa2ee+7hXV5//sXDpr36ynF33/3o7hUV5zY77bQLiySeMh1//AVN3377s97/efCZYx97/Im/Pfn00xc9+fSkv0165om/vfbIcyfvuecB+x988HGDJ7/51FEPP/r4BW9OeeXK+x985oyBQw7vf8wxZ7WCtougH2xwTQU9saNOO61IpoqRI5OHHXZym7ffuX//JydNPsH2rQtfnvz6OVekbup14omjEkOg7dF3m+wDRx55XGtp/ymnnFd64oknJnr3H9Lu1dcnHvram2/+5bWXJo99YdJzl7z46iuj33l/2jnvfvDeeZ989sXohYuXjdWN2N89n11HhHJ9cbLoRkroDR98/NHVL7760pWzvv7y36pu3Go57m1TXp9y0+QXX7/jrdem3Db5jcnXv/DSa6lnH3/y6tenvHXZy6++eiHsL3j+xRfHvvD4Cxc+/9LTZz/x1MvHn376+fudfNaFu1acfFb711//oO9zLz5xxAMTnzv19Sdf+etH06aPzdTV3WhGov+qXlV1w9o1a6+PmokbsvXZm1594bXr33zlrWsztbXXt2jW9CZF0W/hPr4W+ua5GCl/LuSsff+fveuAr6Lo9jNbbkklSC/pCQGkSRVQmg0UsIGAdKR3EEQECShVFOyKonxiJRYEUUFKRCH03jsIBFJv3bt93zkbLkaffu97fgqW2d/950w5c+bMf2Znz84NQZaU+gLnqKFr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"

    doc = SimpleDocTemplate(
        file_path,
        pagesize=A4,
        leftMargin=margin_pt,
        rightMargin=margin_pt,
        topMargin=margin_pt,
        bottomMargin=margin_pt,
    )

    story = []
    styles = getSampleStyleSheet()

    style_normal = ParagraphStyle(
        "NormalText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#646464"),
    )
    style_bold_10 = ParagraphStyle(
        "Bold10Text",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=12,
        textColor=colors.HexColor("#323232"),
    )
    style_normal_10 = ParagraphStyle(
        "Normal10Text",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=12,
        textColor=colors.HexColor("#323232"),
    )

    style_title = ParagraphStyle(
        "TitleText",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#323232"),
    )
    style_right_bold = ParagraphStyle(
        "RightBold",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=12,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#1E1E1E"),
    )
    style_right_italic = ParagraphStyle(
        "RightItalic",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=9,
        leading=11,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#323232"),
    )

    def b64_to_image(b64_str, width_mm, height_mm):
        if not b64_str:
            return None
        try:
            if "," in b64_str:
                b64_str = b64_str.split(",")[1]
            img_data = base64.b64decode(b64_str)
            return Image(
                BytesIO(img_data), width=width_mm * 2.83465, height=height_mm * 2.83465
            )
        except Exception:
            return None

    # 1. Convert millimeter dimensions to ReportLab points (1mm = 2.83465pt)
    logo1 = b64_to_image(companyLogoBase64, 17, 10)  # 17mm x 10mm
    logo2 = b64_to_image(secondLogoBase64, 26, 7)  # 26mm x 7mm

    logo_cells = []

    if logo1 or logo2:
        # Construct side-by-side table for the two logos
        logo_row = []
        col_widths = []

        if logo1:
            logo_row.append(logo1)
            col_widths.append(17 * 2.83465)  # 17mm width
        if logo2:
            logo_row.append(logo2)
            col_widths.append(26 * 2.83465)  # 26mm width

        # Create an inner table for side-by-side logos
        logos_table = Table([logo_row], colWidths=col_widths)
        logos_table.setStyle(
            TableStyle(
                [
                    (
                        "VALIGN",
                        (0, 0),
                        (-1, -1),
                        "BOTTOM",
                    ),  # Align bottoms side-by-side
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    (
                        "RIGHTPADDING",
                        (0, 0),
                        (-1, -1),
                        4,
                    ),  # 4pt space between logo 1 and logo 2
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        logo_cells = [logos_table]
    else:
        # Fallback text if no logos provided
        logo_cells = [
            Paragraph(
                "<font size=18 color='#F4511E'><b>24 X 7 IT Services</b></font>",
                styles["Normal"],
            )
        ]

    header_table = Table([[logo_cells]], colWidths=[524.41])
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(header_table)

    story.append(
        Paragraph("Plot No 5459, Barihapur, Parjang, Dhenkanal-759120", style_normal)
    )
    story.append(
        Paragraph(
            "Email: Pabitra.itservices2023@gmail.com | Phone: 9178512248", style_normal
        )
    )
    story.append(Paragraph("GSTN: 21CIDPM7240R1ZY", style_normal))
    story.append(Spacer(1, 4))

    # Orange Divider Line (#F4511E)
    divider = Table([[""]], colWidths=[524.41], rowHeights=[2])
    divider.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (-1, -1), 1.5, colors.HexColor("#F4511E")),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(divider)
    story.append(Spacer(1, 8))

    # Metadata Row: Ref No & Date
    meta_table = Table(
        [
            [
                Paragraph(
                    f"<b>Ref. No: {data.get('refNo', 'N/A')}</b>", style_normal_10
                ),
                Paragraph(f"Date: {data.get('date', 'N/A')}", style_right_bold),
            ]
        ],
        colWidths=[262.2, 262.2],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 10))

    # Client Info
    story.append(Paragraph("<b>To,</b>", style_bold_10))
    story.append(Paragraph(f"<b>{data.get('clientName', 'N/A')}</b>", style_bold_10))
    client_address = (data.get("clientAddress") or "").replace("\n", "<br/>")
    if client_address:
        story.append(Paragraph(client_address, style_normal_10))
    story.append(Spacer(1, 12))

    # Subheading
    story.append(
        Paragraph(
            f"Sub: Price Quotation For {data.get('quotation_for', 'N/A')}", style_title
        )
    )
    story.append(Spacer(1, 8))
    story.append(Paragraph("<b>Dear Sir,</b>", style_bold_10))
    story.append(
        Paragraph(
            "With due respect, we bring your kind attention that we are submitting our most competitive offer with our terms & conditions in below for your kind consideration.",
            style_normal_10,
        )
    )
    story.append(Spacer(1, 10))

    # --- ITEMS TABLE ---
    col_widths = [34.0, 187.0, 42.5, 42.5, 68.0, 68.0, 82.41]

    table_data = [
        [
            Paragraph("<b>SL.No</b>", style_title),
            Paragraph("<b>ITEM DESCRIPTION</b>", style_title),
            Paragraph("<b>QTY</b>", style_title),
            Paragraph("<b>UNIT</b>", style_title),
            Paragraph("<b>RATE</b>", style_title),
            Paragraph("<b>GST @ 18%</b>", style_title),
            Paragraph("<b>TOTAL AMOUNT</b>", style_title),
        ]
    ]

    items = data.get("items", [])
    for idx, item in enumerate(items, start=1):
        rate_str = f"{item.get('rate', 0.0):,.2f}"
        gst_str = f"{item.get('gst', 0.0):,.2f}"
        total_str = f"{item.get('total', 0.0):,.2f}"

        row = [
            Paragraph(str(idx), style_normal_10),
            Paragraph(item.get("itemDescription", ""), style_normal_10),
            Paragraph(str(item.get("qty", 1)), style_title),
            Paragraph(item.get("unit", "Nos"), style_title),
            Paragraph(rate_str, style_right_bold),
            Paragraph(gst_str, style_right_bold),
            Paragraph(total_str, style_right_bold),
        ]
        table_data.append(row)

    items_table = Table(table_data, colWidths=col_widths, repeatRows=1)

    ts = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F4511E")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E0E0E0")),
    ]

    for i in range(1, len(table_data)):
        if i % 2 == 0:
            ts.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F9F9F9")))

    items_table.setStyle(TableStyle(ts))
    story.append(items_table)
    story.append(Spacer(1, 10))

    # --- FOOTER BLOCK ---
    footer_elements = []

    # Grand Total
    grand_total_val = f"{data.get('grandTotal', 0.0):,.2f}"
    gt_paragraph = Paragraph(
        f"<b>GRAND TOTAL (Inclusive of Tax): &nbsp;&nbsp; INR {grand_total_val}</b>",
        style_right_bold,
    )
    footer_elements.append(gt_paragraph)
    footer_elements.append(Spacer(1, 12))

    # Terms (Left Column)
    terms_p = [
        Paragraph("<b>Terms & Conditions:</b>", style_bold_10),
        Paragraph(
            "<font color='#505050'>1. GST 18% inclusive as per standard regulatory policy.</font>",
            style_normal,
        ),
        Paragraph(
            "<font color='#505050'>2. Delivery within 5 business days post formal reception of purchase order confirmation.</font>",
            style_normal,
        ),
        Paragraph(
            "<font color='#505050'>3. Warranty lifecycle coverage will be managed directly by parent company.</font>",
            style_normal,
        ),
        Paragraph(
            "<font color='#505050'>4. This price quote validation structure holds active for exactly 30 days.</font>",
            style_normal,
        ),
    ]

    if data.get("additional_emi_option"):
        terms_p.append(Spacer(1, 6))
        terms_p.append(Paragraph(data.get("additional_emi_option"), style_normal_10))

    # Stamp & Sign (Right Column)
    stamp_img = b64_to_image(stampBase64, 45, 20)

    sign_p = [
        Paragraph("<b>For M/S 24 X 7 IT SERVICES</b>", style_right_bold),
        Spacer(1, 4),
        stamp_img if stamp_img else Spacer(1, 20),
        Spacer(1, 4),
        Paragraph("Authorized Signatory (Proprietor)", style_right_italic),
    ]

    bottom_table = Table([[terms_p, sign_p]], colWidths=[310.0, 214.41])
    bottom_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    footer_elements.append(bottom_table)

    story.append(KeepTogether(footer_elements))
    doc.build(story)


@app.post("/generatewhatsapplink/{ref_no:path}", tags=["whatsapp"])
def generate_whatsapp_quotation_pdf(ref_no: str, db: SessionDep):
    try:
        # 1. Fetch quotation and db_products from database
        quotation, db_products = crud.get_quotation_by_ref_number(
            session=db, ref_no=ref_no
        )
        if not quotation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Quotation with url_call '{ref_no}' was not found.",
            )

        # 2. Format Items List
        items_list = []
        for p in db_products:
            items_list.append(
                {
                    "itemDescription": getattr(p, "product_name", ""),
                    "unit": getattr(p, "unit", "Nos"),
                    "qty": getattr(p, "quantity", 1),
                    "rate": float(getattr(p, "price", 0.0) or 0.0),
                    "gst": float(getattr(p, "gst", 0.0) or 0.0),
                    "total": float(getattr(p, "total", 0.0) or 0.0),
                }
            )

        # 3. Format Date Helper
        def format_date(val):
            if not val:
                return ""
            if hasattr(val, "strftime"):
                return val.strftime("%d/%m/%Y")
            if hasattr(val, "isoformat"):
                return val.isoformat()
            return str(val)

        # 4. Construct Data Structure for PDF Template
        pdf_data = {
            "refNo": getattr(quotation, "quotation_reference_number", ref_no),
            "date": format_date(
                getattr(
                    quotation, "quotation_date", getattr(quotation, "created_at", None)
                )
            ),
            "clientName": getattr(quotation, "client_employee_id", "N/A"),
            "clientAddress": getattr(
                quotation, "client_address", getattr(quotation, "address", "")
            ),
            "quotation_for": getattr(quotation, "quotation_for", "N/A"),
            "additional_emi_option": getattr(quotation, "additional_offer", None),
            "grandTotal": float(getattr(quotation, "total_amount", 0.0) or 0.0),
            "items": items_list,
        }

        # 5. Output PDF File Path Setup
        safe_filename = f"Quotation_{ref_no.replace('/', '_')}.pdf"
        os.makedirs(PDF_STORAGE_DIR, exist_ok=True)
        file_path = os.path.join(PDF_STORAGE_DIR, safe_filename)

        # 6. Build PDF File
        build_quotation_pdf_file(
            data=pdf_data,
            file_path=file_path,
            company_logo_b64=getattr(quotation, "logo_b64", None),
            stamp_b64=getattr(quotation, "stamp_b64", None),
        )

        # 7. Construct Public PDF Download URL
        public_pdf_url = f"{settings.BASE_URL}/{PDF_STORAGE_DIR}/{safe_filename}"

        # 8. Prepare and Encrypt Response
        response_payload = {
            "success": True,
            "pdf_url": public_pdf_url,
            "ref_no": ref_no,
            "client_phone": getattr(
                quotation, "phone", getattr(quotation, "client_phone", "")
            ),
        }

        encrypted_data = security.encrypt_form_data(response_payload)
        if not encrypted_data:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Outbound encryption failed.",
            )

        return {
            "status": 200,
            "message": "PDF generated and stored successfully",
            "data": encrypted_data,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


# ==========================================
# PROJECT
# ==========================================


@app.post(
    "/projects/",
    response_model=ProjectResponseWrapper,
    status_code=status.HTTP_201_CREATED,
    tags=["project"],
)
async def create_project(
    request: Request, payload: EncryptedFormEnvelope, db: SessionDep
):
    try:
        project_id_str = generate_project_id(db)
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        
        if not decrypted_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Security verification failed. Invalid encryption envelope.",
            )

        decrypted_data["project_id"] = project_id_str
        decrypted_data["roundup"] = decrypted_data.get("roundup", 0)

        # Passes is_state, is_district, and commissions list
        project_create = ProjectCreate(**decrypted_data)
        assigned = crud.create_project(db=db, project_create=project_create)

        return {
            "success": 201,
            "message": "Project Created successfully",
            "data": assigned,
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to create project: {str(e)}",
        )


@app.get("/projects/", response_model=List[ProjectPublic], tags=["project"])
def read_projects(
    db: SessionDep,
    skip: int = 0,
    limit: int = 100,
):
    return crud.get_projects(db=db, skip=skip, limit=limit)


@app.get(
    "/projects/{project_db_id}",
    response_model=ProjectFullDetailsPublic,
    tags=["project"],
)
def read_project(project_db_id: int, db: SessionDep):
    db_project = crud.get_project_by_id(db=db, project_db_id=project_db_id)
    if not db_project:
        raise HTTPException(status_code=404, detail="Project not found")
    return db_project


@app.patch(
    "/projects/{project_db_id}",
    response_model=ProjectPublic,
    tags=["project"],
)
def update_project(
    project_db_id: str,
    project: ProjectUpdate,
    db: SessionDep,
):
    updated = crud.update_project(
        db=db, project_db_id=project_db_id, project_update=project
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Project not found")
    return updated


@app.patch(
    "/projects/updatediscount/{project_id}",
    response_model=ProjectPublic,
    status_code=status.HTTP_200_OK,
    tags=["projects"],
)
def update_project_roundup(
    project_id: str,
    roundup_in: ProjectRoundupUpdate,
    db: SessionDep,
):
    updated_project = crud.update_project_roundup(
        session=db, project_id=project_id, roundup_data=roundup_in
    )
    if not updated_project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return updated_project


@app.delete(
    "/projects/{project_db_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["project"],
)
def delete_project(project_db_id: int, db: SessionDep):
    if not crud.delete_project(db=db, project_db_id=project_db_id):
        raise HTTPException(status_code=404, detail="Project not found")


# @app.post("/projects-expenses/{project_id}",response_model=ProjectExpensePublic,tags=["project"])
# def add_expense(
#     project_id: str,
#     expense: ProjectExpenseBase,
#     db: SessionDep,
# ):
#     return crud.create_sub_item(
#         db, ProjectExpense, project_id, expense.model_dump()
#     )


@app.post(
    "/projects-expenses",
    tags=["projects"],
    status_code=status.HTTP_201_CREATED,
)
async def add_project_expense(
    project_id: str = Form(...),
    expense_type: str = Form(...),
    expense_value: float = Form(...),
    expense_description: str = Form(...),
    expense_proof: Optional[UploadFile] = File(None),
    db: SessionDep = None,
):
    try:
        saved_file_url = None

        # 1. Process and save uploaded file asynchronously
        if expense_proof and expense_proof.filename:
            file_extension = os.path.splitext(expense_proof.filename)[1]
            unique_filename = f"{uuid.uuid4().hex}{file_extension}"
            file_path = os.path.join(UPLOAD_DIR, unique_filename)

            # Non-blocking async file write
            async with aiofiles.open(file_path, "wb") as out_file:
                while content := await expense_proof.read(
                    1024 * 1024
                ):  # Read in 1MB chunks
                    await out_file.write(content)

            # Public URL path stored in DB
            # saved_file_url = f"/static/expense_proofs/{unique_filename}"
            saved_file_url = f"{settings.BASE_URL}/{UPLOAD_DIR}/{unique_filename}"

        # 2. Instantiate Pydantic / SQLModel Create Schema
        expense_in = ProjectExpenseCreate(
            project_id=project_id,
            expense_type=expense_type,
            expense_value=expense_value,
            expense_description=expense_description,
            expense_proof=saved_file_url,
        )

        # 3. Call CRUD function with Pydantic object
        addexpenses = crud.create_project_expense(session=db, expense_in=expense_in)

        return {
            "status": 200,
            "message": "Expense added successfully",
            "data": addexpenses,
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


UPLOAD_DIR = "uploads/documents"
os.makedirs(UPLOAD_DIR, exist_ok=True)


@app.post(
    "/projects/add-document",
    response_model=ProjectDocumentPublic,
    status_code=status.HTTP_201_CREATED,
    tags=["project"],
)
async def add_project_document(
    project_id: str = Form(...),
    document_text: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    document_url: Optional[str] = Form(None),
    db: SessionDep = None,
):
    try:
        final_document_url = document_url

        # Save binary upload if provided
        if file and file.filename:
            file_extension = os.path.splitext(file.filename)[1]
            unique_filename = f"{uuid.uuid4().hex}{file_extension}"
            file_path = os.path.join(UPLOAD_DIR, unique_filename)

            async with aiofiles.open(file_path, "wb") as out_file:
                while content := await file.read(1024 * 1024):
                    await out_file.write(content)
            final_document_url = f"{settings.BASE_URL}/{UPLOAD_DIR}/{unique_filename}"

        if not final_document_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Either a document file or document_url must be provided.",
            )

        document_in = ProjectDocumentCreate(
            project_id=project_id,
            document_text=document_text,
            document_url=final_document_url,
        )

        return crud.create_project_document(session=db, document_in=document_in)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


@app.post(
    "/projects/add-followup",
    response_model=ProjectFollowupPublic,
    tags=["project"],
)
def add_project_followup(
    followup_in: ProjectFollowupCreate,
    db: SessionDep = None,
):
    try:
        return crud.create_project_followup(session=db, followup_in=followup_in)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@app.patch(
    "/projects/{project_id}/status",
    response_model=ProjectPublic,
    status_code=status.HTTP_200_OK,
    tags=["project"],
)
def change_project_status(
    project_id: str,
    status_in: ProjectStatusUpdate,
    db: SessionDep = None,
):
    updated_project = crud.update_project_status(
        session=db, project_id=project_id, status_data=status_in
    )
    if not updated_project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return updated_project


# Create uploads directory
UPLOAD_DIR = "uploads/site_media"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Serve uploaded static files publicly
app.mount("/static/site_media", StaticFiles(directory=UPLOAD_DIR), name="site_media")

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
ALLOWED_VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}


@app.post(
    "/projects-media", tags=["projects"], status_code=status.HTTP_201_CREATED
)
async def upload_site_media(
    project_id: str = Form(...),
    files: list[UploadFile] = File(...),
    db: SessionDep = None,
):
    try:
        uploaded_records = []

        for file in files:
            file_extension = os.path.splitext(file.filename)[1]
            unique_filename = f"{uuid.uuid4().hex}{file_extension}"
            file_path = os.path.join(UPLOAD_DIR, unique_filename)

            # Write file asynchronously
            async with aiofiles.open(file_path, "wb") as out_file:
                while chunk := await file.read(1024 * 1024):
                    await out_file.write(chunk)

            # Public static path to store in database
            # public_path = f"/static/site_media/{unique_filename}"
            public_path = f"{settings.BASE_URL}/{UPLOAD_DIR}/{unique_filename}"

            # Instantiate ProjectImageCreate schema
            image_in = ProjectImageCreate(
                project_id=project_id,
                image_path=public_path,  # 👈 Key must be 'image_path'
                is_thumbnail=False,
            )

            # Call your CRUD function
            db_obj = crud.create_project_image(session=db, image_in=image_in)
            uploaded_records.append(db_obj)

        return {
            "status": 201,
            "message": f"Successfully uploaded {len(uploaded_records)} file(s)",
            "data": uploaded_records,
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/projects/add_employees",
    tags=["projects"],
    status_code=status.HTTP_201_CREATED,
)
def add_project_employee_route(
    payload: EncryptedFormEnvelope,
    db: SessionDep,
):
    try:
        decrypted_data = security.decrypt_form_data(payload.model_dump())
        if not decrypted_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Security verification failed. Invalid encryption envelope.",
            )

        employee_in = ProjectEmployeeCreate(**decrypted_data)
        assigned = crud.add_employee_to_project(session=db, employee_in=employee_in)
        return {
            "success": 201,
            "message": "Employee assigned to project successfully",
            "data": assigned,
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to assign employee to project: {str(e)}",
        )


@app.post(
    "/projects/{project_id}/images/",
    response_model=ProjectImagePublic,
    tags=["project"],
)
def add_image(
    project_id: str,
    image: ProjectImageBase,
    db: SessionDep,
):
    return crud.create_sub_item(db, ProjectImage, project_id, image.model_dump())


@app.post(
    "/projects/{project_id}/documents/",
    response_model=ProjectDocumentPublic,
    tags=["project"],
)
def add_document(
    project_id: str,
    doc: ProjectDocumentBase,
    db: SessionDep,
):
    return crud.create_sub_item(db, ProjectDocument, project_id, doc.model_dump())


UPLOAD_DIR = "uploads/expense"
os.makedirs(UPLOAD_DIR, exist_ok=True)


@app.post(
    "/projects/add-payment",
    status_code=status.HTTP_201_CREATED,
    tags=["project"],
)
async def add_payment(
    project_id: str = Form(...),
    amount: str = Form(...),
    transaction_id: Optional[str] = Form(None),
    transaction_type: str = Form(...),
    transaction_proof: Optional[UploadFile] = File(None),
    description: Optional[str] = Form(None),
    db: SessionDep = None,
):
    try:
        saved_file_url = None

        # 1. Process and save uploaded file asynchronously
        if transaction_proof and transaction_proof.filename:
            file_extension = os.path.splitext(transaction_proof.filename)[1]
            unique_filename = f"{uuid.uuid4().hex}{file_extension}"
            file_path = os.path.join(UPLOAD_DIR, unique_filename)
            async with aiofiles.open(file_path, "wb") as out_file:
                while content := await transaction_proof.read(
                    1024 * 1024
                ):  # Read in 1MB chunks
                    await out_file.write(content)
            saved_file_url = f"{settings.BASE_URL}/{UPLOAD_DIR}/{unique_filename}"

        # 2. Instantiate Pydantic / SQLModel Create Schema
        payment_in = ProjectPaymentCreate(
            project_id=project_id,
            amount=amount,
            transaction_id=transaction_id,
            transaction_type=transaction_type,
            transaction_proof=saved_file_url,
            description=description,
        )

        db_payment = crud.create_project_payment(session=db, payment_in=payment_in)

        return {
            "status": 201,
            "message": "Payment added successfully",
            "data": db_payment,
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


def add_payment(
    project_id: str,
    payment: ProjectPaymentBase,
    db: SessionDep,
):
    return crud.create_sub_item(db, ProjectPayment, project_id, payment.model_dump())


@app.post(
    "/projects/{project_id}/followups/",
    response_model=ProjectFollowupPublic,
    tags=["project"],
)
def add_followup(
    project_id: str,
    followup: ProjectFollowupBase,
    db: SessionDep,
):
    return crud.create_sub_item(db, ProjectFollowup, project_id, followup.model_dump())


@app.get(
    "/fulldetails/{project_id}",
    response_model=ProjectFullDetailsPublic,
    tags=["project"],
)
def read_project_full_details(project_id: str, db: SessionDep):
    db_project = crud.get_project_full_details(db=db, project_id=project_id)
    if not db_project:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")

    valid_bills = [
        b for b in (db_project.bills or [])
        if (b.status or "").lower() != "cancelled"
    ]

    total_bill_value = round(sum(float(b.total_amount or 0.0) for b in valid_bills), 2)
    total_bill_discount = round(sum(float(b.discount or 0.0) for b in valid_bills), 2)
    total_bill_roundoff = round(sum(float(b.round_off or 0.0) for b in valid_bills), 2)

    total_product_cost = crud.calculate_project_product_cost(db, db_project)
    total_project_expense = round(
        sum(float(exp.expense_value or 0.0) for exp in (db_project.expenses or [])), 2
    )
    total_commission_cost = round(
        sum(float(c.commission_amount or 0.0) for c in (db_project.commissions or [])), 2
    )

    # NOTE: If `Bill.total_amount` already has `discount` and `round_off` subtracted
    # when the bill was created, use `total_bill_value` directly as Net Revenue.
    # If `Bill.total_amount` is gross before discount/round_off, subtract both below:
    gross_revenue = (
        total_bill_value
        if valid_bills
        else float(db_project.quotation.total_amount or 0.0) if db_project.quotation else 0.0
    )

    # Deduct discount, roundoff, product cost, project expenses, and commissions
    net_estimated_profit = round(
        gross_revenue
        - total_bill_discount
        - total_bill_roundoff
        - total_product_cost
        - total_project_expense
        - total_commission_cost,
        2,
    )

    response_data = ProjectFullDetailsPublic.model_validate(db_project)
    response_data.total_bill_value = total_bill_value
    response_data.total_bill_discount = total_bill_discount
    response_data.total_bill_roundoff = total_bill_roundoff
    response_data.total_product_cost = total_product_cost
    response_data.total_project_expense = total_project_expense
    response_data.total_commission_cost = total_commission_cost
    response_data.net_estimated_profit = net_estimated_profit

    return response_data

@app.get(
    "/bills/{bill_ref_number:path}/returns",
    response_model=dict,
    tags=["Bills"],
    summary="Get product return history for a bill",
)
def get_bill_returns_route(
    bill_ref_number: str,
    session: SessionDep,
    current_user: CurrentUser,
):
    returns_list = crud.get_bill_return_history(session, bill_ref_number)
    encrypted_data = security.encrypt_form_data(jsonable_encoder(returns_list))
    return {
        "status": 200,
        "data": encrypted_data,
    }


@app.get("/projects/", response_model=List[ProjectPublic], tags=["project"])
def read_all_projects(
    db: SessionDep,
    skip: int = 0,
    limit: int = 100,
):
    return crud.get_all_projects(db=db, skip=skip, limit=limit)


@app.get(
    "/projects/full/",
    response_model=List[ProjectFullDetailsPublic],
    tags=["project"],
)
def read_all_projects_full(
    db: SessionDep,
    skip: int = 0,
    limit: int = 100,
):
    return crud.get_all_projects_full(db=db, skip=skip, limit=limit)


# ==========================================
# EMPLOYEE
# ==========================================


@app.get(
    "/employee/{client_employee_id}",
    response_model=dict,
    tags=["Employee"],
    summary="Get employee details by client_employee_id",
)
def get_employee_by_id_route(
    client_employee_id: str,
    session: SessionDep,
    current_user: CurrentUser,
):
    employee = crud.get_employee_by_client_employee_id(
        session=session, client_employee_id=client_employee_id
    )
    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee with ID '{client_employee_id}' not found.",
        )

    json_safe_data = jsonable_encoder(employee)

    encrypted_data = security.encrypt_form_data(json_safe_data)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": "Employee details fetched successfully",
        "data": encrypted_data,
    }


@app.get(
    "/employees",
    response_model=dict,
    tags=["Employee"],
    summary="Get all employees with their details and assigned projects",
)
def get_all_employees_route(
    db: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
):
    # Fetch employees along with employee_data and project_employees
    employees = crud.get_all_employees_with_details(session=db, skip=skip, limit=limit)

    # Serialize nested relationships cleanly
    json_safe_data = jsonable_encoder(employees)

    # Encrypt serialized payload
    encrypted_data = security.encrypt_form_data(json_safe_data)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {
        "status": 200,
        "message": f"Employee details fetched successfully",
        "data": encrypted_data,
    }


# ==========================================
# BILLS
# ==========================================


@app.get("/nextbillref", tags=["Bills"])
def preview_next_reference_number(db: SessionDep):
    """
    Endpoint for Angular to fetch the next preview reference number.
    """
    next_ref = generate_invoice_ref(db)

    encrypted_data = security.encrypt_form_data(next_ref)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {"status": 200, "message": "Refrence Fetched", "data": encrypted_data}


@app.post(
    "/bills",
    response_model=dict,
    tags=["Bills"],
    summary="Create a new bill with items",
)
def create_bill_route(
    bill_data: EncryptedFormEnvelope,
    session: SessionDep,
    current_user: CurrentUser,
):
    decrypted_data = security.decrypt_form_data(bill_data.model_dump())
    if not decrypted_data:
        raise HTTPException(
            status_code=400,
            detail="Security verification failed. Invalid encryption envelope.",
        )
    try:
        new_bill = crud.create_bill_with_items(
            session=session, bill_data=decrypted_data
        )

        json_safe_data = jsonable_encoder(new_bill)
        encrypted_data = security.encrypt_form_data(json_safe_data)

        return {
            "status": 200,
            "message": "Bill created successfully",
            "data": encrypted_data,
        }
    except HTTPException:
        session.rollback()
        raise
    except Exception as e:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create bill: {str(e)}",
        )


@app.put(
    "/bills/{bill_id}",
    response_model=dict,
    tags=["Bills"],
    summary="Update an existing bill with items",
)
def update_bill_route(
    bill_id: str,
    bill_data: EncryptedFormEnvelope,
    session: SessionDep,
    current_user: CurrentUser,
):
    decrypted_data = security.decrypt_form_data(bill_data.model_dump())
    if not decrypted_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Security verification failed. Invalid encryption envelope.",
        )
    try:
        updated_bill = crud.update_bill_with_items(
            session=session, bill_id=bill_id, bill_data=decrypted_data
        )

        json_safe_data = jsonable_encoder(updated_bill)
        encrypted_data = security.encrypt_form_data(json_safe_data)

        return {
            "status": 200,
            "message": "Bill updated successfully",
            "data": encrypted_data,
        }
    except ValueError as ve:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(ve),
        )
    except Exception as e:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update bill: {str(e)}",
        )


@app.get(
    "/bills",
    response_model=dict,
    tags=["Bills"],
    summary="Get all bills with line items",
)
def get_all_bills_route(
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
):
    """
    Fetch a list of all bills including their nested line item details.
    """
    bills = crud.get_all_bills(session=session, skip=skip, limit=limit)

    # 1. Convert SQLModel instances to JSON-compatible data structures
    json_safe_data = jsonable_encoder(bills)

    # 2. Encrypt the response payload
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 3. Return envelope format
    return {
        "status": 200,
        "message": "Bills fetched successfully",
        "data": encrypted_payload,
    }


@app.patch(
    "/bills/{bill_reference_number:path}/status",
    response_model=BillRead,
    status_code=status.HTTP_200_OK,
    tags=["Bills"],
)
def update_bill_status_endpoint(
    bill_reference_number: str, status_data: BillStatusUpdate, db: SessionDep
):
    """
    Update bill status by bill_refrence_number. Converts route underscores (_)
    back to slashes (/) if required for formatted reference parameters.
    """
    # Reconvert underscores to slashes if formatted (e.g. PRJ_0004 -> PRJ/0004)
    normalized_ref_no = (
        bill_reference_number.replace("_", "/")
        if ("_" in bill_reference_number and "/" not in bill_reference_number)
        else bill_reference_number
    )

    db_bill = crud.get_bill_by_reference_number(db, bill_ref_no=normalized_ref_no)

    if not db_bill:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill with reference number '{normalized_ref_no}' not found.",
        )

    return crud.update_bill_status(db, db_bill=db_bill, status_update=status_data)


@app.patch(
    "/bills/{bill_reference_number:path}/billstatus",
    response_model=BillRead,
    status_code=status.HTTP_200_OK,
    tags=["Bills"],
)
def update_bill_status_endpoint(
    bill_reference_number: str, status_data: BillStatusStatusUpdate, db: SessionDep
):
    """
    Update bill status by bill_refrence_number or url_call.
    """
    slash_ref_no = bill_reference_number.replace("_", "/")
    underscore_ref_no = bill_reference_number.replace("/", "_")

    statement = select(Bill).where(
        (Bill.bill_refrence_number == slash_ref_no)
        | (Bill.bill_refrence_number == bill_reference_number)
        | (Bill.url_call == underscore_ref_no)
    )
    db_bill = db.exec(statement).first()

    if db_bill is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bill with reference number '{bill_reference_number}' not found.",
        )

    return crud.update_bill_status_status(db, db_bill=db_bill, status_update=status_data)
@app.post(
    "/bills/return-product",
    response_model=dict,
    tags=["Bills"],
    summary="Process a customer product return and restock inventory",
)
def return_bill_product_route(
    envelope: EncryptedFormEnvelope,
    session: SessionDep,
    current_user: CurrentUser,
):
    decrypted_data = security.decrypt_form_data(envelope.model_dump())
    if not decrypted_data:
        raise HTTPException(
            status_code=400,
            detail="Security verification failed. Invalid encryption envelope.",
        )

    try:
        return_req = ProductReturnRequest(**decrypted_data)
        result = crud.process_customer_product_return(
            session=session, return_req=return_req
        )

        json_safe_data = jsonable_encoder(result)
        encrypted_data = security.encrypt_form_data(json_safe_data)

        return {
            "status": 200,
            "message": "Product return processed successfully",
            "data": encrypted_data,
        }
    except HTTPException:
        session.rollback()
        raise
    except Exception as e:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process product return: {str(e)}",
        )
    
# @app.get("/bills/{bill_refrence_number}",response_model=dict,tags=["Bills"],summary="Get single bill details by reference number",)
# def get_single_bill_route(
#     bill_refrence_number: str,
#     session: SessionDep,
#     current_user: CurrentUser,
# ):
#     formatted_ref_no = bill_refrence_number.replace("_", "/")
#     bill = crud.get_bill_by_reference(
#         session=session, bill_refrence_number=formatted_ref_no
#     )

#     if not bill:
#         raise HTTPException(
#             status_code=status.HTTP_404_NOT_FOUND,
#             detail=f"Bill '{formatted_ref_no}' not found."
#         )
#     items_list = []
#     for item in bill.items:
#         item_dict = item.model_dump(by_alias=True) if hasattr(item, "model_dump") else item.dict(by_alias=True)
#         items_list.append(item_dict)

#     bill_dict = bill.model_dump() if hasattr(bill, "model_dump") else bill.dict()
#     bill_dict["items"] = items_list
#     json_safe_data = jsonable_encoder(bill_dict)
#     encrypted_payload = security.encrypt_form_data(json_safe_data)

#     return {
#         "status": 200,
#         "message": "Bill details fetched successfully",
#         "data": encrypted_payload
#     }


@app.get(
    "/bills/{url_call}", response_model=BillFullResponse, tags=["project"]
)
def get_bill_by_url_call(url_call: str, db: SessionDep):
    bill = crud.get_bill_by_url_call(db=db, url_call=url_call)
    if not bill:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bill not found",
        )
        
    return bill


@app.get(
    "/projects/employee_payments/{client_employee_id}",
    response_model=List[PaymentResponse],
    tags=["project"],
)
def get_payments_by_employee(client_employee_id: str, db: SessionDep):
    payments = crud.get_payments_by_client_employee_id(
        db, client_employee_id=client_employee_id
    )
    return payments


@app.post(
    "/projects/employee_payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["project"],
)
def add_payment(payment: PaymentCreate, db: SessionDep):
    try:
        return crud.create_payment(db=db, payment=payment)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get(
    "/projects/employee_payments_project_id/{project_id}",
    response_model=List[PaymentResponse],
    tags=["project"],
)
def get_payments_by_employee(project_id: str, db: SessionDep):
    payments = crud.get_payments_by_project_id(db, project_id=project_id)
    return payments


@app.get(
    "/employees/{client_employee_id}/full-details",
    response_model=dict,
    tags=["employee"],
)
def read_employee_full_details(client_employee_id: str, db: SessionDep):
    # 1. Fetch aggregated data via crud.py
    user, projects, received_payments = crud.get_full_employee_data(
        db, client_employee_id
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee with client_employee_id '{client_employee_id}' not found.",
        )

    if user.role != "admin" and user.role != "superadmin" and user.role != "employee":
            raise HTTPException(
                status_code=401, detail="Login allowed for admin users only."
            )

    # 2. Map models into Pydantic schema instance
    response_dto = EmployeeFullDetailResponse(
        client_employee_id=user.client_employee_id,
        name=user.name,
        email=user.email,
        phone=user.phone,
        role=user.role,
        organisation_name=user.organisation_name,
        address=user.address,
        district=user.district,
        state=user.state,
        pincode=user.pincode,
        employee_data=user.employee_data,
        managed_projects=projects,
        received_payments=received_payments,
        profile_avatar=user.profile_avatar,
        allowed_modules=getattr(user, "allowed_modules", []) or [],  # <-- Pass allowed_modules
    )

    # 3. Convert Pydantic instance to JSON-serializable dictionary
    json_safe_data = jsonable_encoder(response_dto)

    # 4. Encrypt payload
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    # 5. Return JSON matching EncryptedEnvelope structure
    return {
        "status": 200,
        "message": "Employee Details fetched successfully",
        "data": encrypted_payload,
    }


@app.get(
    "/jobs/generate-reference-id",
    status_code=status.HTTP_200_OK,
    tags=["Jobs"],
)
def get_next_job_reference_id(db: SessionDep):
    next_ref_id = generate_job_id(db)
    
    encrypted_data = security.encrypt_form_data(next_ref_id)
    if not encrypted_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )

    return {"status": 200, "message": "Refrence Fetched", "data": encrypted_data}


@app.post(
    "/jobs",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    tags=["Jobs"],
)
def create_new_job(job_in: JobCreate, db: SessionDep):
    jobs = crud.create_job(db, job_in)
    json_safe_data = jsonable_encoder(jobs)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Job Fetched Successfully",
        "data": encrypted_payload,
    }


@app.patch("/jobs/{job_id}", response_model=JobRead, tags=["Jobs"])
def update_job_by_id(job_id: str, job_update: JobUpdate, db: SessionDep):
    normalized_job_id = (
        job_id.replace("_", "/") if ("_" in job_id and "/" not in job_id) else job_id
    )

    updated_job = crud.update_job(
        db, job_id_str=normalized_job_id, job_update=job_update
    )
    if not updated_job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with reference ID '{normalized_job_id}' not found.",
        )
    return updated_job


@app.get("/jobs", response_model=dict, tags=["Jobs"])
def read_all_jobs(
    db: SessionDep,
    skip: int = 0,
    limit: int = 100,
):
    jobs = crud.get_all_jobs(db, skip=skip, limit=limit)
    json_safe_data = jsonable_encoder(jobs)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Job Fetched Successfully",
        "data": encrypted_payload,
    }


@app.get(
    "/jobs/{job_id:path}",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    tags=["Jobs"],
)
def get_job_details(job_id: str, db: SessionDep):
    """
    Retrieves job details by job_id. Automatically converts underscores (_)
    back to slashes (/) to support formatted route parameters from Angular.
    """
    # Reconvert underscores to slashes if the route received formatted params (e.g. ITS_JOB_26-27_001)
    normalized_job_id = (
        job_id.replace("_", "/") if ("_" in job_id and "/" not in job_id) else job_id
    )

    job_record = crud.get_job_by_job_id(db, job_id_str=normalized_job_id)

    if not job_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with reference ID '{normalized_job_id}' not found.",
        )

    return job_record


@app.get(
    "/job-requests",
    response_model=dict,
    tags=["Jobs"],
)
def read_job_requests(
    db: SessionDep,
    skip: int = 0,
    limit: int = 100,
    job_status: Optional[str] = None,  # Renamed to avoid shadowing http_status
):
    job_requests = crud.get_all_job_requests(
        db=db, skip=skip, limit=limit, status=job_status
    )

    # 1. If job_requests is a list of ORM objects with relationships, validate via schema
    # Otherwise jsonable_encoder handles plain ORM lists/dicts:
    json_safe_data = jsonable_encoder(job_requests)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": http_status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }


# 2. GET: Fetch single job request by ID
@app.get(
    "/job-requests/{request_id}",
    response_model=JobRequestResponse,
    tags=["Jobs"],
)
def read_job_request(
    request_id: int,
    db: SessionDep,
):
    db_request = crud.get_job_request_by_id(db=db, request_id=request_id)
    if not db_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job request with ID {request_id} not found",
        )
    return db_request


# 3. PATCH/PUT: Update request status
@app.patch(
    "/job-requests/{request_id}/status",
    response_model=JobRequestResponse,
    tags=["Jobs"],
)
def update_status(
    request_id: int,
    status_data: JobRequestStatusUpdate,
    db: SessionDep,
):
    updated_request = crud.update_job_request_status(
        db=db, request_id=request_id, new_status=status_data.request_status
    )
    if not updated_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job request with ID {request_id} not found",
        )
    return updated_request


# 4. DELETE: Remove job request
@app.delete(
    "/job-requests/{request_id}",
    status_code=status.HTTP_200_OK,
    tags=["Jobs"],
)
def remove_job_request(
    request_id: int,
    db: SessionDep,
):
    success = crud.delete_job_request(db=db, request_id=request_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job request with ID {request_id} not found",
        )
    return {"message": f"Job request {request_id} deleted successfully"}


@app.post("/auth/refresh-token", response_model=TokenResponse, tags=["Auth"])
def refresh_session_token(payload: TokenRefreshRequest, db: SessionDep):
    """Refreshes the access token and resets session expiration timer."""
    new_token_data = crud.process_token_refresh(db, payload.refresh_token)

    if not new_token_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    return new_token_data

# ========================================================
# 1. TRAININGS ENDPOINTS
# ========================================================

@app.get(
    "/trainings/generate-reference-id",
    status_code=status.HTTP_200_OK,
    tags=["Trainings"],
)
def get_next_training_reference_id(db: SessionDep):
    next_ref_id = generate_training_id(db)
    return {
        "status": 200,
        "message": "Reference ID generated successfully",
        "training_id": next_ref_id,
    }

@app.get("/trainings", response_model=List[TrainingResponse], tags=["Trainings"])
def read_all_trainings(
    db: SessionDep,
    skip: int = 0, 
    limit: int = 100, 
    active_only: bool = False, 
    
):
    return crud.get_trainings(db, skip=skip, limit=limit, active_only=active_only)


@app.get("/trainings/{training_id_or_id}", response_model=TrainingResponse, tags=["Trainings"])
def read_training(training_id_or_id: str, db: SessionDep):
    if training_id_or_id.isdigit():
        training = crud.get_training_by_id(db, id=int(training_id_or_id))
    else:
        training = crud.get_training_by_training_id(db, training_id=training_id_or_id)
        
    if not training:
        raise HTTPException(status_code=404, detail="Training not found")
    return training

@app.post("/trainings", response_model=TrainingResponse, status_code=status.HTTP_201_CREATED, tags=["Trainings"])
async def add_training(
    db: SessionDep,
    training_id: str = Form(...),
    training_title: str = Form(...),
    training_description: Optional[str] = Form(None),
    instructor_name: Optional[str] = Form(None),
    duration: Optional[str] = Form(None),
    mode: Optional[str] = Form("Online"),
    start_date: Optional[str] = Form(None),   # Accept as str to avoid validation crash
    start_time: Optional[str] = Form(None),   # If you are passing start_time
    is_active: Optional[str] = Form("true"),  # Accept as str from FormData
    image: Optional[UploadFile] = File(None),
):
    # 1. Check if training_id already exists
    existing = crud.get_training_by_training_id(db, training_id)
    if existing:
        raise HTTPException(status_code=400, detail="Training ID already exists")

    # 2. Parse Date safely
    parsed_date = None
    if start_date and start_date.strip():
        try:
            # Handles 'YYYY-MM-DD' or 'YYYY-MM-DDTHH:mm'
            clean_date = start_date.split("T")[0].split(" ")[0]
            parsed_date = datetime.strptime(clean_date, "%Y-%m-%d").date()
        except ValueError:
            parsed_date = None

    # 3. Parse Boolean safely from FormData string
    active_bool = str(is_active).lower() in ("true", "1", "yes")

    # 4. Save uploaded image file to disk
    image_url_path = save_uploaded_file(image, "training", "uploads/documents")
    image_url_path = f"{settings.BASE_URL}/{image_url_path}"

    # 5. Save to database
    training_dto = TrainingCreate(
        training_id=training_id,
        training_title=training_title,
        training_description=training_description,
        instructor_name=instructor_name,
        duration=duration,
        mode=mode,
        start_date=parsed_date,
        is_active=active_bool,
        image=image_url_path
    )

    return crud.create_training(db, training_dto)


@app.put("/trainings/{id}", response_model=TrainingResponse, tags=["Trainings"])
def modify_training(id: int, training_data: TrainingUpdate, db: SessionDep):
    updated = crud.update_training(db, id=id, training_data=training_data)
    if not updated:
        raise HTTPException(status_code=404, detail="Training not found")
    return updated


@app.delete("/trainings/{id}", status_code=status.HTTP_200_OK, tags=["Trainings"])
def remove_training(id: int, db: SessionDep):
    deleted = crud.delete_training(db, id=id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Training not found")
    return {"message": f"Training #{id} deleted successfully"}



@app.patch("/trainings/{training_id}/status", response_model=TrainingResponse, tags=["Trainings"])
def update_training_status_endpoint(
    training_id: int,
    status_data: TrainingStatusUpdate,
    db: SessionDep
):
    updated_training = crud.update_training_active_status(
        db=db,
        training_id_or_id=training_id,
        is_active=status_data.is_active
    )
    if not updated_training:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f"Training with ID #{training_id} not found"
        )
    return updated_training


# ========================================================
# 2. TRAINING REQUESTS ENDPOINTS
# ========================================================

@app.get("/training-requests", response_model=List[TrainingRequestResponse], tags=["Training Requests"])
def read_all_training_requests(
    db: SessionDep,
    skip: int = 0, 
    limit: int = 100, 
    status: Optional[str] = None, 
    
):
    return crud.get_training_requests(db, skip=skip, limit=limit, status=status)


@app.post("/training-requests", response_model=TrainingRequestResponse, status_code=status.HTTP_201_CREATED, tags=["Training Requests"])
def submit_training_request(request_data: TrainingRequestCreate, db: SessionDep):
    return crud.create_training_request(db, request_data)


@app.patch("/training-requests/{id}/status", response_model=TrainingRequestResponse, tags=["Training Requests"])
def modify_training_request_status(
    id: int, 
    status_payload: TrainingRequestStatusUpdate, 
    db: SessionDep
):
    updated = crud.update_training_request_status(db, id=id, new_status=status_payload.request_status)
    if not updated:
        raise HTTPException(status_code=404, detail="Training request not found")
    return updated


@app.delete("/training-requests/{id}", status_code=status.HTTP_200_OK, tags=["Training Requests"])
def remove_training_request(id: int, db: SessionDep):
    deleted = crud.delete_training_request(db, id=id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Training request not found")
    return {"message": f"Training request #{id} deleted successfully"}



# ============================================================
# Dashboard API Endpoints
# ============================================================

@app.get("/dashboard/kpis", response_model=dict, tags=["Dashboard"])
def read_kpis(db: SessionDep):
    kpisdata = crud.get_dashboard_kpis(db)
    json_safe_data = jsonable_encoder(kpisdata)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }


@app.get("/analytics/financials", response_model=dict, tags=["Dashboard"])
def read_financial_chart(db: SessionDep):
    finances = crud.get_revenue_chart_data(db)
    json_safe_data = jsonable_encoder(finances)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }


@app.get("/projects-watchlist", response_model=dict, tags=["Dashboard"])
def read_active_projects(db: SessionDep):
        watchlist = crud.get_active_projects_watchlist(db)
        json_safe_data = jsonable_encoder(watchlist)
        encrypted_payload = security.encrypt_form_data(json_safe_data)
    
        if not encrypted_payload:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Outbound encryption failed.",
            )
        
        return {
            "status": status.HTTP_200_OK,
            "message": "Data Fetched Successfully",
            "data": encrypted_payload,
        }


@app.get("/leads/priority", response_model=dict, tags=["Dashboard"])
def read_priority_leads(db: SessionDep):
        priority = crud.get_priority_leads(db)
        json_safe_data = jsonable_encoder(priority)
        encrypted_payload = security.encrypt_form_data(json_safe_data)
    
        if not encrypted_payload:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Outbound encryption failed.",
            )
        
        return {
            "status": status.HTTP_200_OK,
            "message": "Data Fetched Successfully",
            "data": encrypted_payload,
        }


@app.get("/hr/overview", response_model=dict, tags=["Dashboard"])
def read_hr_overview(db: SessionDep):
    overview = crud.get_hr_overview(db)
    json_safe_data = jsonable_encoder(overview)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }

@app.get("/analytics/pipeline-health", response_model=dict, tags=["Dashboard"])
def read_pipeline_health(db: SessionDep):
    pipelinehealth = crud.get_pipeline_health(db)
    json_safe_data = jsonable_encoder(pipelinehealth)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }

@app.get("/dashboard/summary-counts", response_model=DashboardSummaryOut, tags=["Dashboard"])
def get_summary_counts(db: SessionDep):
    return crud.get_dashboard_summary_counts(db)


@app.get("/dashboard/today-follow-ups", response_model=List[TodayFollowUpOut], tags=["Dashboard"])
def get_today_followups(db: SessionDep):
    return crud.get_today_follow_ups(db)

@app.get(
    "/clients/{client_identifier:path}/financial-overview",
    response_model=ClientFinancialOverview,
    status_code=status.HTTP_200_OK,
    tags=["Client Financials"],
    summary="Get full client profile with project balances, bills, and payments",
)
def get_client_financial_overview(
    client_identifier: str,
    db: SessionDep,
):
    """
    Retrieves full details for a client:
    - Normalizes URL parameters (e.g. converting `_` back to `/` for formatted employee IDs like `EMP_2026_01`).
    - Gathers client profile, all linked projects, quotations, bills with line items, and payment transactions.
    - Computes `total_billed`, `total_paid`, and `pending_payment` per project and across the client's account.
    """
    # Reconvert underscores to slashes if formatted via route parameters
    normalized_identifier = (
        client_identifier.replace("_", "/")
        if ("_" in client_identifier and "/" not in client_identifier)
        else client_identifier
    )

    overview = crud.get_client_full_financial_details(
        db=db, identifier=normalized_identifier
    )

    if not overview:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Client with identifier '{normalized_identifier}' not found.",
        )

    return overview


@app.post("/sendTrainingInvitationEmail", tags=["SendInvitation"])
def send_training_invitation_endpoint(payload: TrainingInvitationEmailRequest):
    try:
        send_taining_email(
            email=payload.email,
            name=payload.name,
            subject=payload.subject,
            video_call_link=payload.video_call_link,
            training_title=payload.training_title,
            training_id=payload.training_id,
        )
        return {"status": "success", "message": "Invitation mail sent successfully!"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to send email: {str(e)}")



@app.get("/stocks", response_model=dict, tags=["Stock"])
def read_all_stocks( db: SessionDep, skip: int = 0, limit: int = 100,):
    all_stocks = crud.get_all_stocks(db, skip=skip, limit=limit)
    json_safe_data = jsonable_encoder(all_stocks)
    encrypted_payload = security.encrypt_form_data(json_safe_data)

    if not encrypted_payload:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Outbound encryption failed.",
        )
    
    return {
        "status": status.HTTP_200_OK,
        "message": "Data Fetched Successfully",
        "data": encrypted_payload,
    }


@app.post("/stocks", response_model=StockResponse, status_code=status.HTTP_201_CREATED, tags=["Stock"])
def create_stock_with_file(
    db: SessionDep,
    product_name: str = Form(...),
    product_quantity: int = Form(0),
    amount: Decimal = Form(...),
    hsn_number: Optional[str] = Form(None),
    bill_number: Optional[str] = Form(None),
    status: Optional[str] = Form("AVAILABLE"),
    bill_file: Optional[UploadFile] = File(None),
    
):
    saved_file_path = save_uploaded_file(bill_file, "bill", "uploads/bill") if bill_file else None
    image_url_path = f"{settings.BASE_URL}/{saved_file_path}"
    stock_data = StockCreate(
        product_name=product_name,
        product_quantity=product_quantity,
        amount=amount,
        hsn_number=hsn_number,
        bill_number=bill_number,
        bill_file_path=image_url_path,
        status=status,
    )
    return crud.create_stock(db, stock_data)


@app.put("/stocks/{stock_id}", response_model=StockResponse, tags=["Stock"])
def update_stock_with_file(
    db: SessionDep,
    stock_id: int,
    product_name: Optional[str] = Form(None),
    product_quantity: Optional[int] = Form(None),
    amount: Optional[Decimal] = Form(None),
    hsn_number: Optional[str] = Form(None),
    bill_number: Optional[str] = Form(None),
    status: Optional[str] = Form(None),
    bill_file: Optional[UploadFile] = File(None),
    
):
    saved_file_path = save_uploaded_file(bill_file, "bill", "uploads/bill") if bill_file else None
    image_url_path = f"{settings.BASE_URL}/{saved_file_path}"

    update_payload = StockUpdate(
        product_name=product_name,
        product_quantity=product_quantity,
        amount=amount,
        hsn_number=hsn_number,
        bill_number=bill_number,
        status=status,
        bill_file_path=image_url_path,
    )
    updated = crud.update_stock(db, stock_id, update_payload)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Stock item not found"
        )
    return updated


@app.patch("/stocks/{stock_id}/status", response_model=StockResponse, tags=["Stock"])
def change_stock_status(
    stock_id: int,
    status_payload: StockStatusUpdate,
    db: SessionDep,
):
    updated = crud.update_stock_status(db, stock_id, status_payload)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Stock item not found"
        )
    return updated


@app.delete("/stocks/{stock_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Stock"])
def remove_stock(stock_id: int, db: SessionDep,):
    deleted = crud.delete_stock(db, stock_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Stock item not found"
        )
    return None








@app.get("/assets", response_model=List[AssetResponse], tags=["Assets"])
def read_all_assets(
    db: SessionDep, skip: int = 0, limit: int = 100,
):
    return crud.get_all_assets(db, skip=skip, limit=limit)


@app.post(
    "/assets",
    response_model=AssetResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Assets"]
)
def create_asset_with_file(
    db: SessionDep,
    name: str = Form(...),
    amount: Decimal = Form(...),
    bill_number: Optional[str] = Form(None),
    status: Optional[str] = Form("ACTIVE"),
    bill_file: Optional[UploadFile] = File(None),
):
    saved_file_path = save_uploaded_file(bill_file, "bill", "uploads/bill") if bill_file else None
    image_url_path = f"{settings.BASE_URL}/{saved_file_path}"

    asset_data = AssetCreate(
        name=name,
        amount=amount,
        bill_number=bill_number,
        bill_file_path=image_url_path,
        status=status,
    )
    return crud.create_asset(db, asset_data)


@app.put("/assets/{asset_id}", response_model=AssetResponse, tags=["Assets"])
def update_asset_with_file(
    db: SessionDep,
    asset_id: int,
    name: Optional[str] = Form(None),
    amount: Optional[Decimal] = Form(None),
    bill_number: Optional[str] = Form(None),
    status: Optional[str] = Form(None),
    bill_file: Optional[UploadFile] = File(None),
):
    saved_file_path = save_uploaded_file(bill_file, "bill", "uploads/bill") if bill_file else None
    image_url_path = f"{settings.BASE_URL}/{saved_file_path}"

    update_payload = AssetUpdate(
        name=name,
        amount=amount,
        bill_number=bill_number,
        status=status,
        bill_file_path=image_url_path,
    )
    updated = crud.update_asset(db, asset_id, update_payload)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found"
        )
    return updated


@app.patch("/assets/{asset_id}/status", response_model=AssetResponse, tags=["Assets"])
def change_asset_status(
    asset_id: int,
    status_payload: AssetStatusUpdate,
    db: SessionDep,
):
    updated = crud.update_asset_status(db, asset_id, status_payload)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found"
        )
    return updated


@app.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Assets"])
def remove_asset(asset_id: int, db: SessionDep,):
    deleted = crud.delete_asset(db, asset_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found"
        )
    return None


@app.get("/metrics", response_model=AccountsOverviewMetrics, tags=["Accounts"])
def read_accounts_metrics(db: SessionDep,):
    return crud.get_accounts_overview(db)


@app.get("/ledger", response_model=List[UnifiedTransactionRead], tags=["Accounts"])
def read_ledger(db: SessionDep,limit: int = 50, ):
    return crud.get_unified_ledger(db, limit=limit)


@app.get("/banks", response_model=List[BankAccountRead], tags=["Accounts"])
def read_bank_accounts(db: SessionDep,):
    return crud.get_bank_accounts(db)


@app.post("/banks", response_model=BankAccountRead, tags=["Accounts"])
def create_bank(account: BankAccountCreate, db: SessionDep,):
    return crud.create_bank_account(db, account)


@app.get("/expenses/general", response_model=List[GeneralExpenseRead], tags=["Accounts"])
def read_general_expenses(db: SessionDep,):
    return crud.get_general_expenses(db)


@app.post("/expenses/general", response_model=GeneralExpenseRead, tags=["Accounts"])
def create_expense(
    expense: GeneralExpenseCreate, db: SessionDep,
):
    return crud.create_general_expense(db, expense)

@app.post("/unlock-screen", tags=["Auth"])
def unlock_screen(payload: UnlockRequest, db: SessionDep):
    if not payload.identifier or not payload.password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Identifier and password are required.",
        )

    is_valid = crud.verify_user_lock_password(
        db, payload.identifier, payload.password
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password. Please try again.",
        )

    return {"success": True, "message": "Screen unlocked successfully"}


@app.get("/user-info/{identifier}", tags=["Auth"])
def get_user_lock_info(identifier: str, db: SessionDep):
    # Lookup by id or email or client_employee_id
    query = select(User)
    if identifier.isdigit():
        query = query.where(User.id == int(identifier))
    else:
        query = query.where(User.email == identifier)
    
    user = db.exec(query).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    return {
        "id": user.id,
        "name": user.name or "Administrator",
        "email": user.email,
        "role": user.role or "admin",
        "profile_avatar": user.profile_avatar  # URL or base64 from users table
    }

# ============================================================
# Employee CRUD Begin
# ============================================================

@app.get(
    "/employee-projects/{client_employee_id}",
    response_model=List[EmployeeProjectDetailsOut],
    tags=["Employee Project"]
)
def fetch_employee_projects(client_employee_id: str, db: SessionDep):
    data = crud.get_employee_project_quotation_details(
        db, client_employee_id=client_employee_id
    )
    if not data:
        raise HTTPException(
            status_code=404, detail="No projects found for the given employee ID"
        )
    return data


@app.get("/notifications/unread",tags=["Notification"])
def get_unread_notifications(db: SessionDep, current_user: User = Depends(get_current_user)):
    statement = (
        select(Notification)
        .where(
            Notification.user_id == current_user.id,
            Notification.read_at == None
        )
        .order_by(desc(Notification.created_at))
        .limit(10)
    )
    return db.exec(statement).all()

@app.patch("/notifications/{notification_id}/read",tags=["Notification"])
def mark_notification_as_read(notification_id: int, db: SessionDep, current_user: User = Depends(get_current_user)):
    notif = db.get(Notification, notification_id)
    if not notif or notif.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    
    notif.read_at = datetime.utcnow()
    db.add(notif)
    db.commit()
    return {"success": True}


@app.get("/available-projects",tags=["Employee Dashboard"])
def get_available_projects(
    db: SessionDep, 
    current_user: User = Depends(get_current_user)
):
    return crud.get_available_projects_for_employee(db=db, employee=current_user)

@app.post("/accept-project", status_code=status.HTTP_201_CREATED,tags=["Employee Dashboard"])
def accept_project(
    payload: AcceptProjectRequest,
    db: SessionDep,
    current_user: User = Depends(get_current_user)
):
    try:
        assignment = crud.accept_project_by_employee(
            db=db,
            project_id=payload.project_id,
            employee_client_id=current_user.client_employee_id,
            visit_date=payload.visit_date,
            visit_time=payload.visit_time,
            notes=payload.notes
        )
        return {
            "success": True,
            "message": "Project accepted successfully and visit recorded.",
            "data": assignment
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to accept project: {str(e)}"
        )

@app.get("/bills/tax-report", response_model=BillTaxReportSummary, tags=["Bills"])
def get_bills_tax_report(
    db: SessionDep,
    client_employee_id: Optional[str] = Query(None, description="Optional filter by client ID")
):
    return crud.get_bills_tax_breakdown(db, client_employee_id=client_employee_id)



@app.get(
    "/project-payment-status/{client_employee_id}",
    tags=["Employee Dashboard"],
    status_code=status.HTTP_200_OK,
)
def get_project_payment_status(client_employee_id: str, db: SessionDep):
    try:
        data = crud.get_user_project_payment_summary(
            db=db, client_employee_id=client_employee_id
        )

        encrypted_data = security.encrypt_form_data(jsonable_encoder(data))
        if not encrypted_data:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Encryption of response payload failed.",
            )

        return {
            "status": 200,
            "message": "Payment status summary fetched successfully.",
            "data": encrypted_data,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to fetch payment status: {str(e)}",
        )


@app.get("/grievances",
    tags=["Grievances"],
    status_code=status.HTTP_200_OK)
def list_grievances(user_id: str, user_role: str, db: SessionDep):
    """
    Returns tickets according to visibility permissions.
    """
    data = crud.get_visible_grievances(db, user_role=user_role, user_id=user_id)
    return {"status": 200, "data": data}


@app.post("/grievances/details",
    tags=["Grievances"],
    status_code=status.HTTP_200_OK)
def get_grievance_details(payload: ViewTicketRequest, db: SessionDep):
    grievance = crud.get_grievance_by_id(db, payload.grievance_id)
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance ticket not found")

    if payload.user_role.lower() != "admin":
        if not crud.check_employee_project_access(db, grievance, payload.user_id):
            raise HTTPException(status_code=403, detail="Access denied. You do not own this project.")

    details = crud.get_grievance_details_with_thread(db, payload.grievance_id)
    return {"status": 200, "data": details}


@app.post("/grievances/status",
    tags=["Grievances"],
    status_code=status.HTTP_200_OK)
def update_status(payload: StatusUpdateRequest, db: SessionDep):
    updated = crud.update_grievance_status(db, payload.grievance_id, payload.status, payload.resolution_remarks)
    
    # Notify Customer about status change
    client_uid = crud.get_user_id_by_code(db, updated.client_employee_id)
    if client_uid:
        crud.insert_notification(
            db,
            user_id=client_uid,
            n_type="grievance",
            title=f"Ticket {updated.ticket_number} Updated",
            message=f"Your ticket status has been changed to '{updated.status}'.",
            payload={"ticket_id": updated.id, "ticket_number": updated.ticket_number, "status": updated.status},
            priority=updated.priority.lower()
        )
    return {"status": 200, "message": f"Status updated to {updated.status}"}


@app.post("/grievances/reply",
    tags=["Grievances"],
    status_code=status.HTTP_200_OK)
def reply_grievance(payload: ReplyCreateRequest, db: SessionDep):
    grievance = crud.get_grievance_by_id(db, payload.grievance_id)
    reply = crud.create_grievance_reply(db, payload.grievance_id, payload.sender_id, payload.message, payload.is_internal_note)

    if payload.user_role == "client":
        # Client replied -> Notify Admins & Engineer
        crud.notify_admin_and_assignee(
            db,
            n_type="grievance",
            title=f"New Reply on Ticket {grievance.ticket_number}",
            message=f"Client added a message: {payload.message[:80]}...",
            payload={"ticket_id": grievance.id, "ticket_number": grievance.ticket_number},
            engineer_code=grievance.assigned_engineer_id
        )
    else:
        # Staff replied -> Notify Client (if not marked internal)
        if not payload.is_internal_note:
            client_uid = crud.get_user_id_by_code(db, grievance.client_employee_id)
            if client_uid:
                crud.insert_notification(
                    db,
                    user_id=client_uid,
                    n_type="grievance",
                    title=f"Support Response on {grievance.ticket_number}",
                    message="Our support team has posted a reply to your complaint.",
                    payload={"ticket_id": grievance.id, "ticket_number": grievance.ticket_number}
                )
    return {"status": 200, "message": "Reply posted and notification sent."}

@app.get("/engineers", tags=["Engineers"], status_code=status.HTTP_200_OK)
def list_engineers(db: SessionDep):
    """
    Returns list of engineers/employees for ticket assignment dropdowns.
    """
    data = crud.get_all_engineers(db)
    return {"status": 200, "data": data}


@app.post("/grievances/assign",tags=["Grievances"],)
def assign_engineer(payload: AssignEngineerRequest, db: SessionDep):
    updated = crud.assign_engineer_to_grievance(db, payload.grievance_id, payload.assigned_engineer_id)

    # Notify Assigned Engineer
    if payload.assigned_engineer_id:
        eng_uid = crud.get_user_id_by_code(db, payload.assigned_engineer_id)
        if eng_uid:
            crud.insert_notification(
                db,
                user_id=eng_uid,
                n_type="grievance",
                title=f"Assigned to Ticket {updated.ticket_number}",
                message=f"You have been assigned as lead engineer for ticket: '{updated.subject}'.",
                payload={"ticket_id": updated.id, "ticket_number": updated.ticket_number},
                priority=updated.priority.lower()
            )
    return {"status": 200, "message": "Engineer assigned and notified."}



@app.get("/service-requests", tags=["Service Requests"], status_code=status.HTTP_200_OK)
def list_service_requests(user_id: str, user_role: str, db: SessionDep):
    data = crud.get_visible_service_requests(db, user_role=user_role, user_id=user_id)
    return {"status": 200, "data": data}


@app.post("/service-requests/details", tags=["Service Requests"], status_code=status.HTTP_200_OK)
def view_service_request_details(payload: ViewServiceRequestSchema, db: SessionDep):
    data = crud.get_service_request_details(db, payload.request_id)
    if not data:
        raise HTTPException(status_code=404, detail="Service request not found")
    return {"status": 200, "data": data}


@app.post("/service-requests/assign", tags=["Service Requests"])
def assign_service_request_engineer(payload: AssignRequestSchema, db: SessionDep):
    if payload.admin_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admins can assign service engineers.")

    updated = crud.assign_engineer_to_request(db, payload.request_id, payload.assigned_engineer_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Service request not found")

    # Notify Assigned Engineer
    if payload.assigned_engineer_id:
        eng_uid = crud.get_user_id_by_code(db, payload.assigned_engineer_id)
        if eng_uid:
            crud.insert_notification(
                db,
                user_id=eng_uid,
                n_type="service_request",
                title=f"Assigned to Service Request {updated.request_number}",
                message=f"You are assigned to service order: '{updated.service_title}' ({updated.service_category}).",
                payload={
                    "request_id": updated.id,
                    "request_number": updated.request_number,
                    "url": "/admin/service-requests"
                },
                priority=updated.priority.lower()
            )

    return {"status": 200, "message": "Engineer assigned and notified."}


@app.post("/service-requests/status", tags=["Service Requests"])
def update_service_request_status(payload: StatusUpdateSchema, db: SessionDep):
    updated = crud.update_service_request_status(
        db,
        request_id=payload.request_id,
        status=payload.status,
        admin_remarks=payload.admin_remarks,
        quotation_reference_number=payload.quotation_reference_number
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Service request not found")

    # Notify Customer about status change / quotation availability
    client_uid = crud.get_user_id_by_code(db, updated.client_employee_id)
    if client_uid:
        extra_msg = f" (Quotation: {updated.quotation_reference_number})" if updated.quotation_reference_number else ""
        crud.insert_notification(
            db,
            user_id=client_uid,
            n_type="service_request",
            title=f"Request {updated.request_number} Updated",
            message=f"Your service request status is now '{updated.status}'{extra_msg}.",
            payload={
                "request_id": updated.id,
                "request_number": updated.request_number,
                "status": updated.status,
                "quotation_ref": updated.quotation_reference_number,
                "url": "/service-requests"
            },
            priority=updated.priority.lower()
        )

    return {"status": 200, "message": f"Status updated to {updated.status}"}


@app.post("/service-requests/notes", tags=["Service Requests"])
def add_service_request_note(payload: NoteCreateSchema, db: SessionDep):
    sr = db.query(ServiceRequest).filter(ServiceRequest.id == payload.request_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Service request not found")

    note = crud.add_service_request_note(
        db,
        request_id=payload.request_id,
        sender_id=payload.sender_id,
        message=payload.message,
        is_internal_note=payload.is_internal_note
    )

    if payload.user_role == "client":
        # Client added note -> Notify Admins & Assigned Engineer
        crud.notify_admin_and_assignee(
            db,
            n_type="service_request",
            title=f"New Note on Request {sr.request_number}",
            message=f"Client update: {payload.message[:80]}...",
            payload={
                "request_id": sr.id,
                "request_number": sr.request_number,
                "url": "/admin/service-requests"
            },
            engineer_code=sr.assigned_engineer_id
        )
    else:
        # Staff replied -> Notify Client (if not an internal note)
        if not payload.is_internal_note:
            client_uid = crud.get_user_id_by_code(db, sr.client_employee_id)
            if client_uid:
                crud.insert_notification(
                    db,
                    user_id=client_uid,
                    n_type="service_request",
                    title=f"Service Team Note: {sr.request_number}",
                    message="Our service team has posted an update to your request.",
                    payload={
                        "request_id": sr.id,
                        "request_number": sr.request_number,
                        "url": "/service-requests"
                    }
                )

    return {"status": 200, "message": "Note added and notification dispatched.", "note_id": note.id}



# ==========================================
# PRODUCT ROUTES (/products)
# ==========================================
@app.get("/products", tags=["Inventory"])
def list_products(db: SessionDep):
    return crud.get_all_products(db)


@app.post("/products", tags=["Inventory"])
def add_product(payload: ProductCreate, db: SessionDep):
    return crud.create_product(db, payload.model_dump())


@app.put("/products/{product_id}", tags=["Inventory"])
def edit_product(product_id: int, payload: ProductUpdate, db: SessionDep):
    return crud.update_product(db, product_id, payload.model_dump(exclude_unset=True))


@app.patch("/products/{product_id}/status", tags=["Inventory"])
def change_product_status(product_id: int, payload: StatusUpdate, db: SessionDep):
    return crud.update_product_status(db, product_id, payload.status)


@app.delete("/products/{product_id}", tags=["Inventory"])
def remove_product(product_id: int, db: SessionDep):
    return crud.delete_product(db, product_id)


# ==========================================
# STOCK MOVEMENTS ROUTES (/stock-movements)
# ==========================================
@app.get("/stock-movements", tags=["Inventory"])
def list_stock_movements(db: SessionDep):
    return crud.get_all_movements(db)


@app.post("/stock-movements", tags=["Inventory"])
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
        # ext = os.path.splitext(bill_file.filename)[1]
        # unique_name = f"{uuid.uuid4().hex}{ext}"
        # disk_path = os.path.join(UPLOAD_DIR, unique_name)
        # with open(disk_path, "wb") as buffer:
        #     shutil.copyfileobj(bill_file.file, buffer)
        # saved_file_path = f"/uploads/bills/{unique_name}"
        saved_file_path =save_uploaded_file(bill_file, "", "uploads/purchase_stock_bill")
        purchase_stock_bill_url =f"{settings.BASE_URL}/{saved_file_path}"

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
        bill_file_path=purchase_stock_bill_url,
        reason=reason,
    )
    return {"message": "Stock movement recorded", "id": movement.id}


@app.get("/products/{product_id}/hsn", response_model=ProductHsnResponse, tags=["Inventory"])
def fetch_product_hsn(product_id: int, db: SessionDep):
    result = crud.get_product_hsn_by_id(db, product_id)
    if not result:
        raise HTTPException(status_code=404, detail=f"Product with id {product_id} not found")
    return result

@app.get(
    "/vendor-bills",
    response_model=dict,
    tags=["Inventory"],
    summary="List vendor purchase bills with paid and remaining balances",
)
def get_vendor_bills_route(
    session: SessionDep,
    current_user: CurrentUser,
):
    data = crud.get_vendor_bills_summary(session)
    encrypted_data = security.encrypt_form_data(jsonable_encoder(data))
    return {"status": 200, "data": encrypted_data}


@app.post(
    "/vendor-bills/pay",
    response_model=dict,
    tags=["Inventory"],
    summary="Record a payment against a vendor purchase bill",
)
def pay_vendor_bill_route(
    envelope: EncryptedFormEnvelope,
    session: SessionDep,
    current_user: CurrentUser,
):
    decrypted = security.decrypt_form_data(envelope.model_dump())
    if not decrypted:
        raise HTTPException(
            status_code=400,
            detail="Security verification failed. Invalid encryption envelope.",
        )

    try:
        req = VendorPaymentCreate(**decrypted)
        result = crud.record_vendor_bill_payment(session, req)
        encrypted_data = security.encrypt_form_data(jsonable_encoder(result))
        return {
            "status": 200,
            "message": "Vendor payment recorded successfully",
            "data": encrypted_data,
        }
    except HTTPException:
        session.rollback()
        raise
    except Exception as e:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to record vendor payment: {str(e)}",
        )


@app.post(
    "/stock-movements/purchase-bill",
    response_model=dict,
    tags=["Inventory"],
    summary="Record a multi-item vendor purchase bill and restock inventory",
)
async def create_purchase_bill_stock_route(
    session: SessionDep,
    current_user: CurrentUser,
    bill_number: str = Form(...),
    items_json: str = Form(...),
    supplier_name: Optional[str] = Form(None),
    reason: Optional[str] = Form(None),
    bill_file: Optional[UploadFile] = File(None),
):
    try:
        items = json.loads(items_json)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid items payload format.")

    purchase_stock_bill_url: Optional[str] = None
    if bill_file and bill_file.filename:
        saved_file_path = save_uploaded_file(bill_file, "", "uploads/purchase_stock_bill")
        if saved_file_path:
            purchase_stock_bill_url = f"{settings.BASE_URL}/{saved_file_path}"

    try:
        result = crud.record_multi_item_purchase_in(
            session=session,
            bill_number=bill_number,
            supplier_name=supplier_name,
            items=items,
            bill_file_path=purchase_stock_bill_url,
            reason=reason,
        )
        return {"status": 200, "message": "Vendor purchase bill recorded", "data": result}
    except HTTPException:
        session.rollback()
        raise
    except Exception as e:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to record purchase bill: {str(e)}",
        )