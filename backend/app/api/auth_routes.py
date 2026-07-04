"""Authentication routes: register and login."""
from fastapi import APIRouter, HTTPException, status, Response
from pydantic import BaseModel, Field

from app.auth import hash_password, verify_password, create_access_token
from app.db import get_user_by_username, create_user

router = APIRouter()


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)


class AuthResponse(BaseModel):
    token: str
    username: str


@router.post("/register", response_model=AuthResponse)
async def register(body: AuthRequest, response: Response):
    """Register a new user."""
    existing = await get_user_by_username(body.username)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists",
        )

    password_hash = hash_password(body.password)
    user_id = await create_user(body.username, password_hash)

    token = create_access_token(data={"sub": body.username})

    # Set cookie
    response.set_cookie(
        key="agentview_token",
        value=token,
        httponly=True,
        max_age=7 * 24 * 3600,
        samesite="lax",
    )

    return AuthResponse(token=token, username=body.username)


@router.post("/login", response_model=AuthResponse)
async def login(body: AuthRequest, response: Response):
    """Login with username and password."""
    user = await get_user_by_username(body.username)
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    token = create_access_token(data={"sub": body.username})

    # Set cookie
    response.set_cookie(
        key="agentview_token",
        value=token,
        httponly=True,
        max_age=7 * 24 * 3600,
        samesite="lax",
    )

    return AuthResponse(token=token, username=body.username)