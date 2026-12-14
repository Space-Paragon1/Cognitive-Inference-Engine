"""
/auth — registration, sign-in and its renewal, where the student is signed in,
the current user, onboarding, "Export my data" and "Delete my data and account".
"""

from __future__ import annotations

import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from ..db.erase import delete_account
from ..db.export import export_filename, export_head, export_json, export_timeline_csv
from ..db.sign_ins import SignInsDB
from ..db.users import UserRecord, UsersDB
from .email import deliver_email_confirmation, deliver_password_reset
from .labels import sign_in_label
from .ratelimit import client_ip, enforce
from .schemas import (
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResetCheckOut,
    ResetCheckRequest,
    ResetPasswordRequest,
    SignInOut,
    SignInsOut,
    TokenResponse,
    UserOut,
    VerifyEmailOut,
    VerifyEmailRequest,
)
from .service import (
    access_token_seconds,
    create_access_token,
    create_email_token,
    get_current_user,
    hash_password,
    user_for_email_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _get_users_db(request: Request) -> UsersDB:
    return request.app.state.users_db


def _get_sign_ins_db(request: Request) -> SignInsDB:
    return request.app.state.sign_ins_db


def _account_user(
    request: Request, current_user: UserRecord = Depends(get_current_user)
) -> UserRecord:
    """
    The signed-in student, limited per account (generous: the app reads /auth/me
    on every start). Routes with a tighter limit of their own call enforce().
    """
    enforce(request, "account_user", str(current_user.id))
    return current_user


def _tokens(user_id: int, sign_in_id: int, refresh_token: str) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user_id, sign_in_id),
        expires_in=access_token_seconds(),
        refresh_token=refresh_token,
    )


def _sign_in(request: Request, user_id: int, client: str | None) -> TokenResponse:
    """Start a sign-in here, named after the app or browser."""
    label = sign_in_label(request.headers.get("user-agent"), client)
    started = request.app.state.sign_ins_db.create(user_id, label)
    return _tokens(user_id, started.sign_in.id, started.refresh_token)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    users_db: UsersDB = Depends(_get_users_db),
):
    """Create a new user account, email it a confirmation link, and return a token."""
    enforce(request, "register_ip", client_ip(request))
    if users_db.get_by_email(body.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists",
        )
    user = users_db.create_user(body.email, hash_password(body.password))
    # Ids aren't reused, but if a restored database ever gives one out again,
    # the new account mustn't be shut out with the deleted one.
    request.app.state.engines.reopen(user.id)
    outbox = request.app.state.outbox
    if outbox.can_send:
        background.add_task(
            deliver_email_confirmation, outbox, user.id, user.email, create_email_token(user)
        )
    return _sign_in(request, user.id, body.client)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, users_db: UsersDB = Depends(_get_users_db)):
    """Sign in: an access token, and a refresh token that keeps the sign-in going."""
    email_key = body.email.lower().strip()
    # Checked before the (deliberately slow) password hash, so brute force is
    # capped per account and per address.
    enforce(request, "login_ip", client_ip(request))
    enforce(request, "login_email", email_key)
    user = users_db.get_by_email(body.email)
    if not verify_password(body.password, user.hashed_password if user else None):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    request.app.state.rate_limiters["login_email"].reset(email_key)
    return _sign_in(request, user.id, body.client)


_SIGNED_OUT = "This sign-in has ended. Sign in again."


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, request: Request, users_db: UsersDB = Depends(_get_users_db)):
    """
    New tokens for a sign-in, for its refresh token. The refresh token changes
    each time; the one just replaced works for 30 more seconds, and using it
    after that ends the sign-in (it was copied). 401 once the sign-in has ended.
    """
    enforce(request, "refresh_token", body.refresh_token[-16:])
    renewed = request.app.state.sign_ins_db.renew(body.refresh_token)
    if renewed is None or users_db.get_by_id(renewed.sign_in.user_id) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_SIGNED_OUT)
    return _tokens(renewed.sign_in.user_id, renewed.sign_in.id, renewed.refresh_token)


@router.post("/logout")
def logout(body: RefreshRequest, request: Request):
    """
    Sign out here: ends the sign-in, so its access token stops working too. The
    refresh token is the proof, so it works with an expired access token. The
    answer is the same whether or not the sign-in still existed.
    """
    enforce(request, "logout_ip", client_ip(request))
    request.app.state.sign_ins_db.end_by_token(body.refresh_token)
    return {"signed_out": True}


@router.get("/me/sign-ins", response_model=SignInsOut)
def list_sign_ins(
    request: Request,
    current_user: UserRecord = Depends(_account_user),
    sign_ins_db: SignInsDB = Depends(_get_sign_ins_db),
):
    """Where the student is signed in, most recently used first."""
    here = request.state.sign_in_id
    return SignInsOut(sign_ins=[
        SignInOut(
            id=s.id,
            label=s.label,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            current=s.id == here,
        )
        for s in sign_ins_db.list_for(current_user.id)
    ])


@router.delete("/me/sign-ins/{sign_in_id}")
def end_sign_in(
    sign_in_id: int,
    current_user: UserRecord = Depends(_account_user),
    sign_ins_db: SignInsDB = Depends(_get_sign_ins_db),
):
    """Sign out of one place. Its tokens stop working straight away."""
    if not sign_ins_db.end(current_user.id, sign_in_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such sign-in")
    return {"signed_out": 1}


@router.post("/me/sign-ins/end-others")
def end_other_sign_ins(
    request: Request,
    current_user: UserRecord = Depends(_account_user),
    sign_ins_db: SignInsDB = Depends(_get_sign_ins_db),
):
    """
    Sign out of every other device and browser; this one stays signed in.
    Paired sources (the extensions and the desktop agent) aren't sign-ins: they
    are disconnected under /devices.
    """
    ended = sign_ins_db.end_all(current_user.id, keep=request.state.sign_in_id)
    return {"signed_out": ended}


def _user_out(user: UserRecord) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        created_at=user.created_at,
        onboarded_at=user.onboarded_at,
        email_verified_at=user.email_verified_at,
    )


@router.get("/me", response_model=UserOut)
def me(current_user: UserRecord = Depends(_account_user)):
    """Return the currently authenticated user."""
    return _user_out(current_user)


@router.post("/me/onboarded", response_model=UserOut)
def onboarded(
    current_user: UserRecord = Depends(_account_user),
    users_db: UsersDB = Depends(_get_users_db),
):
    """
    Record that the student finished (or skipped) onboarding, so no device
    shows it again. Doing it again keeps the first time.
    """
    current_user.onboarded_at = users_db.mark_onboarded(current_user.id)
    return _user_out(current_user)


def _download(body, media_type: str, filename: str) -> StreamingResponse:
    return StreamingResponse(
        body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/me/export")
def export_my_data(request: Request, current_user: UserRecord = Depends(get_current_user)):
    """
    Everything CLR stores about the student, as one JSON file: the account,
    settings, tasks, sessions, directive pauses, devices and the whole
    timeline. Signed-in students only; at most 10 exports an hour.
    """
    enforce(request, "export_user", str(current_user.id))
    db = request.app.state.db_engine
    now = time.time()
    head = export_head(db, current_user, now)
    return _download(
        export_json(db, head, current_user.id), "application/json", export_filename(now)
    )


@router.get("/me/export/timeline.csv")
def export_my_timeline(request: Request, current_user: UserRecord = Depends(get_current_user)):
    """The whole timeline as CSV, for a spreadsheet. Counts towards the same limit."""
    enforce(request, "export_user", str(current_user.id))
    return _download(
        export_timeline_csv(request.app.state.db_engine, current_user.id),
        "text/csv; charset=utf-8",
        export_filename(time.time(), "timeline", "csv"),
    )


@router.post("/me/delete")
def delete_my_account(
    body: DeleteAccountRequest,
    request: Request,
    current_user: UserRecord = Depends(get_current_user),
):
    """
    Delete the account and everything CLR stores about it: the timeline, tasks,
    sessions, settings, directive pauses, paired devices (their tokens stop
    working), pairing codes, reset links, feedback and check-ins. Needs the
    password again; at most 5 tries in 15 minutes. Cannot be undone.
    """
    enforce(request, "delete_user", str(current_user.id))
    if not verify_password(body.password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password is incorrect")
    # Stop its engine first, so nothing is written for it once the rows are gone.
    registry = request.app.state.engines
    registry.drop(current_user.id)
    try:
        removed = delete_account(request.app.state.db_engine, current_user.id)
    except Exception:
        registry.reopen(current_user.id)       # nothing was removed
        raise
    return {"deleted": True, "removed": removed}


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    users_db: UsersDB = Depends(_get_users_db),
):
    """
    Email a password-reset link if the account exists. The answer is the same
    either way, and the email goes out after it, so neither what the engine
    says nor how fast it says it shows whether an address has an account.
    """
    enforce(request, "forgot_ip", client_ip(request))
    enforce(request, "forgot_email", body.email.lower().strip())
    user = users_db.get_by_email(body.email)
    if user:
        token = users_db.create_reset_token(user.id)
        background.add_task(
            deliver_password_reset, request.app.state.outbox, user.id, user.email, token
        )
    return {"detail": "If that email is registered, a reset link has been sent."}


_RESET_LINK_INVALID = "Reset link is invalid or has expired."


@router.post("/reset-password/check", response_model=ResetCheckOut)
def check_reset_link(
    body: ResetCheckRequest, request: Request, users_db: UsersDB = Depends(_get_users_db)
):
    """
    Which account a reset link is for, and until when it works, so the form can
    show it. Only the emailed link's holder can ask, and they could already set
    the password. The link stays usable.
    """
    enforce(request, "reset_ip", client_ip(request))
    info = users_db.reset_token_info(body.token)
    user = users_db.get_by_id(info[0]) if info else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RESET_LINK_INVALID)
    return ResetCheckOut(email=user.email, expires_at=info[1])


@router.post("/reset-password", response_model=TokenResponse)
def reset_password(
    body: ResetPasswordRequest, request: Request, users_db: UsersDB = Depends(_get_users_db)
):
    """
    Verify the reset token and set a new password. Every sign-in ends (whoever
    knew the old password may be signed in somewhere), and a new one starts here.
    """
    enforce(request, "reset_ip", client_ip(request))
    user_id = users_db.get_valid_reset_token(body.token)
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_RESET_LINK_INVALID)
    users_db.update_password(user_id, hash_password(body.new_password))
    users_db.consume_reset_token(body.token)
    # The link came to that inbox, so the address is the student's.
    users_db.mark_email_verified(user_id)
    request.app.state.sign_ins_db.end_all(user_id)
    return _sign_in(request, user_id, body.client)


_CONFIRM_LINK_INVALID = "Confirmation link is invalid or has expired."


@router.post("/me/verify-email/send")
def send_email_confirmation(
    request: Request,
    background: BackgroundTasks,
    current_user: UserRecord = Depends(get_current_user),
):
    """Email the student a new link to confirm their address."""
    if current_user.email_verified_at is not None:
        return {"sent": False, "detail": "Your email is already confirmed."}
    enforce(request, "verify_send_user", str(current_user.id))
    outbox = request.app.state.outbox
    if not outbox.can_send:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email isn't set up on this server yet.",
        )
    background.add_task(
        deliver_email_confirmation,
        outbox, current_user.id, current_user.email, create_email_token(current_user),
    )
    return {"sent": True, "detail": "Confirmation link sent."}


@router.post("/verify-email", response_model=VerifyEmailOut)
def verify_email(
    body: VerifyEmailRequest, request: Request, users_db: UsersDB = Depends(_get_users_db)
):
    """
    Confirm an address from the emailed link. Needs no sign-in: the link is the
    proof. Opening it again is fine. A link for an address the account no longer
    has, or for a deleted account, doesn't work.
    """
    enforce(request, "verify_ip", client_ip(request))
    user = user_for_email_token(body.token, users_db)
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_CONFIRM_LINK_INVALID)
    when = users_db.mark_email_verified(user.id)
    return VerifyEmailOut(email=user.email, email_verified_at=when)
