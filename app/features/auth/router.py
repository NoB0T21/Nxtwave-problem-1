from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.features.auth.schemas import TokenRequest, TokenResponse
from app.features.auth.service import AuthenticationError, authenticate_agent

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/token", response_model=TokenResponse)
async def issue_token(
    payload: TokenRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    """Exchange agent_id and client_secret for a short-lived JWT."""
    try:
        return await authenticate_agent(
            session=session,
            agent_id=payload.agent_id,
            client_secret=payload.client_secret,
            settings=settings,
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
