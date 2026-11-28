from typing import List

from fastapi import (
    APIRouter,
    UploadFile,
    File,
    Depends,
    HTTPException,
    status,
)

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.database import get_db
from app.core.security import get_current_user, require_admin
from app.models.models import User


from app.services.hr_contact_excel_service import (
    ALLOWED_EXTENSIONS,
    get_file_extension,
    process_hr_contacts_file,
)
from app.schemas.fresh_contacts import (
    AddFreshContactRequest,
    BulkAddFreshContactsRequest,
    FreshContactResponse,
)
from app.services.fresh_contact_service import (
    create_fresh_contact,
    create_fresh_contacts_bulk,
    list_fresh_contacts,
    edit_fresh_contact,
    remove_fresh_contact,
)


# All routes here operate on the v2 schema only:
# `hr_contacts_v2`, `hr_contact_emails`, `hr_contact_phones`.
# Mounted under `/hr-contacts/v2` (see main.py). Every route needs a
# signed-in user (get_current_user below); some also need an admin.
#
# One DB session per request:
#   `db: AsyncSession = Depends(get_db)` makes FastAPI open one session for
#   the request, hand it to the route and close it after the response. The
#   route passes that same `db` to the service -> repository, so the whole
#   request uses a single pool connection instead of opening its own ones.
router = APIRouter(
    tags=["HR Contacts"],
    dependencies=[Depends(get_current_user)],
)


@router.post(
    "/upload-file", dependencies = [Depends(require_admin)]
)
async def upload_hr_contacts_file(
    file: UploadFile = File(...),
    # AsyncSession: every DB call made with `db` below must be awaited.
    db: AsyncSession = Depends(get_db),
):
    """
    Upload HR contacts from:

        .xlsx
        .xls
        .xlsm
        .xlsb
        .ods
        .csv

    Supports:

        - Multiple emails in one row
        - Multiple emails in subsequent rows
        - Multiple phones
        - Missing phones
        - Extra email columns
        - Duplicate detection
        - Existing contacts
    """

    # ========================================================
    # Filename validation
    # ========================================================

    print("Filename:", file.filename)
    print("Content type:", file.content_type)

    if not file.filename:

        raise HTTPException(
            status_code=400,
            detail="File name is required.",
        )

    # ========================================================
    # Extension validation
    # ========================================================

    extension = get_file_extension(
        file.filename
    )

    if extension not in ALLOWED_EXTENSIONS:

        raise HTTPException(
            status_code=400,
            detail={
                "message": "Unsupported file format.",
                "supported_formats": sorted(
                    ALLOWED_EXTENSIONS
                ),
            },
        )

    try:

        # ====================================================
        # Read file
        # ====================================================

        contents = await file.read()

        if not contents:

            raise HTTPException(
                status_code=400,
                detail="Uploaded file is empty.",
            )

        # ====================================================
        # Process
        # ====================================================

        result = await process_hr_contacts_file(
            contents=contents,
            filename=file.filename,
            db=db,
        )

        # ====================================================
        # Validation failure
        # ====================================================

        if (
            result["status"]
            == "validation_failed"
        ):

            raise HTTPException(
                status_code=400,
                detail=result,
            )

        return result

    except HTTPException:
        raise

    except ValueError as exc:

        await db.rollback()

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception:

        await db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Failed to process uploaded file.",
        )

    finally:

        await file.close()


@router.post("/add", status_code=status.HTTP_201_CREATED)
async def add_hr_contact_v2(
    payload: AddFreshContactRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Adds a single HR contact into `hr_contacts_v2`. Any signed-in user may
    add one (the router requires a login); contacts are shared by everyone.
    Bulk add and file upload stay admin-only. When the email or phone
    already belongs to a contact, the reply describes that contact, so its
    email is masked for non-admins (app/core/masking.py).
    """
    # `db` always goes first: service -> repository use this same session
    return await create_fresh_contact(db, payload, current_user)


@router.post("/bulk-add", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def bulk_add_hr_contacts_v2(payload: BulkAddFreshContactsRequest, db: AsyncSession = Depends(get_db)):
    """
    Admin only: adds multiple HR contacts into `hr_contacts_v2` in a single
    JSON request (saved together with one commit at the end).
    """
    return await create_fresh_contacts_bulk(db, payload)


@router.get("/list", response_model=List[FreshContactResponse])
async def get_hr_contacts_v2(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieves all HR contacts from `hr_contacts_v2`, including their full
    `hr_contact_emails` and `hr_contact_phones` lists. Any signed-in user
    can view them, but emails and phone numbers are shown only to admins
    (app/core/masking.py). Search, filters and paging run in the UI.
    """
    return await list_fresh_contacts(db, current_user)


@router.put("/{contact_id}", dependencies=[Depends(require_admin)])
async def update_hr_contact_v2(contact_id: int, payload: AddFreshContactRequest, db: AsyncSession = Depends(get_db)):
    """
    Admin only: replaces a contact's details and its email/phone lists.
    Send the same body as `/add`; emails/phones left out are removed.
    """
    return await edit_fresh_contact(db, contact_id, payload)


@router.delete("/{contact_id}", dependencies=[Depends(require_admin)])
async def delete_hr_contact_v2(contact_id: int, db: AsyncSession = Depends(get_db)):
    """
    Admin only: deletes a contact together with its emails and phones.
    """
    return await remove_fresh_contact(db, contact_id)


