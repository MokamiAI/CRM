import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, plan_room, require_role
from app.core.exceptions import PermissionDeniedError
from app.core.exceptions import ConflictError
from app.models.user import User
from app.services import password_service
from app.services.invite_service import InviteService
from app.core.database import CommitBeforeResponseRoute
from app.models.enums import UserRole
from app.schemas.user import CostAccessUpdate, InvoiceCorrectionsUpdate, UserCreate, UserOut, UserUpdate
from app.services.billing_service import BillingService
from app.repositories.company_settings_repository import CompanySettingsRepository
from app.services.user_service import UserService
from app.services.verification_service import VerificationService

router = APIRouter(route_class=CommitBeforeResponseRoute, prefix="/users", tags=["users"], dependencies=[Depends(require_role(UserRole.ADMIN))])


@router.post("", response_model=UserOut, status_code=201, dependencies=[Depends(plan_room("users"))])
async def create_user(data: UserCreate, db: AsyncSession = Depends(get_db), admin: User = Depends(get_current_user)):
    """Adds a person. Without a password they're invited by email and
    choose their own; with one (older flow), they're asked to confirm."""
    user = await UserService(db).create_user(data)
    company = await CompanySettingsRepository(db).get_current()
    if data.password:
        await VerificationService(db).send(user, company_name=company.company_name)
    else:
        await InviteService(db).send(user, admin, company.company_name)
    await db.refresh(user)
    return user


@router.post("/{user_id}/invite", response_model=UserOut)
async def resend_invite(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), admin: User = Depends(get_current_user)):
    """A fresh invitation link, for someone who hasn't joined yet."""
    user = await UserService(db).get_user(user_id)
    if not user.invite_pending:
        raise ConflictError("This person has already joined", "INVITE_ALREADY_ACCEPTED")
    company = await CompanySettingsRepository(db).get_current()
    await InviteService(db).send(user, admin, company.company_name)
    await db.refresh(user)
    return user


@router.post("/{user_id}/password-reset", status_code=202)
async def send_password_reset(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), admin: User = Depends(get_current_user)):
    """Emails the person a link to choose a new password themselves."""
    user = await UserService(db).get_user(user_id)
    company = await CompanySettingsRepository(db).get_current()
    sender = f"{admin.full_name} from {company.company_name}" if company.company_name else admin.full_name
    await password_service.send_for(db, user, sender)
    return {"ok": True}


@router.get("", response_model=list[UserOut])
async def list_users(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    return await UserService(db).list_users(offset=offset, limit=limit)


@router.get("/{user_id}", response_model=UserOut)
async def get_user(user_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await UserService(db).get_user(user_id)


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(user_id: uuid.UUID, data: UserUpdate, db: AsyncSession = Depends(get_db)):
    service = UserService(db)
    if data.is_active and not (await service.get_user(user_id)).is_active:
        await BillingService(db).check_room("users")  # reactivating takes a seat
    return await service.update_user(user_id, data)


# ---------- Costs and bills: the account owner decides ----------


def _owner(user: User) -> User:
    if not user.is_account_owner:
        raise PermissionDeniedError("Only the account owner can do this", "OWNER_ONLY")
    return user


@router.put("/{user_id}/cost-access", response_model=UserOut)
async def set_cost_access(
    user_id: uuid.UUID, data: CostAccessUpdate, db: AsyncSession = Depends(get_db), me: User = Depends(get_current_user)
):
    """Who else may see costs and bills (view), or also change them (manage)."""
    _owner(me)
    return await UserService(db).set_cost_access(user_id, data.cost_access)


@router.put("/{user_id}/invoice-corrections", response_model=UserOut)
async def set_invoice_corrections(user_id: uuid.UUID, data: InvoiceCorrectionsUpdate, db: AsyncSession = Depends(get_db)):
    """Trust a staff member to correct sent invoices (void and reissue) and
    void debit notes, like a manager. Admins and managers always can."""
    return await UserService(db).set_invoice_corrections(user_id, data.allowed)


@router.post("/{user_id}/mfa-reset", response_model=UserOut)
async def reset_mfa(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), me: User = Depends(get_current_user)):
    """For someone who lost their phone: two-step sign-in off and signed out
    everywhere; they set it up again when they next sign in. Not for
    yourself, and not for the account owner (YGT support does that, after
    checking who's asking)."""
    from app.services.auth_service import reset_mfa as reset

    user = await UserService(db).get_user(user_id)
    if user.id == me.id:
        raise ConflictError("You can't reset your own two-step sign-in. Ask another admin.", "MFA_RESET_SELF")
    if user.is_account_owner:
        raise PermissionDeniedError("Only YGT support can reset the account owner's two-step sign-in", "MFA_RESET_OWNER")
    await reset(db, user)
    return user


@router.post("/{user_id}/make-owner", response_model=UserOut)
async def hand_over_ownership(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), me: User = Depends(get_current_user)):
    """Hand the account (and control of costs) to another admin. The former
    owner keeps managing costs."""
    _owner(me)
    return await UserService(db).hand_over(me, user_id)
