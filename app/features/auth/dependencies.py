from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.features.agents.models import Agent
from app.features.agents.repository import AgentRepository

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_agent(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Agent:
    """Resolve and validate the authenticated active agent from the JWT bearer token."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        agent_id = decode_access_token(credentials.credentials, settings.JWT_SECRET)
    except (jwt.PyJWTError, ValueError) as exc:
        raise unauthorized from exc

    agent = await AgentRepository().get_by_id(session, agent_id)
    if agent is None or not agent.is_active:
        raise unauthorized

    return agent
