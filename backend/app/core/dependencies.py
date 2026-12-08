"""FastAPI dependencies: authenticated user and role checks.

Every authenticated request loads the user from the database, so a disabled
account or a deleted user loses access immediately.
"""

from typing import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

_CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def user_from_token(token: str, db: Session) -> User:
    payload = decode_access_token(token)
    if not payload or "user_id" not in payload:
        raise _CREDENTIALS_ERROR
    user = db.get(User, int(payload["user_id"]))
    if user is None or not user.is_active:
        raise _CREDENTIALS_ERROR
    return user


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    return user_from_token(token, db)


def require_role(allowed_roles: list[str]) -> Callable:
    def checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles and not current_user.is_superuser:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return current_user

    return checker


def get_org_id(user: User) -> int:
    if user.organization_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User is not in an organization")
    return user.organization_id
