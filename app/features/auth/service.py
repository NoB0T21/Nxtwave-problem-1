import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import create_access_token, verify_secret
from app.features.agents.repository import AgentRepository
from app.features.auth.schemas import TokenResponse


class AuthenticationError(AppError):
    """Raised when agent credentials or token are invalid."""


async def authenticate_agent(
    session: AsyncSession,
    agent_id: uuid.UUID,
    client_secret: str,
    settings: Settings,
    repository: AgentRepository | None = None,
) -> TokenResponse:
    """Validate agent credentials and issue a signed JWT."""
    repo = repository or AgentRepository()
    agent = await repo.get_by_id(session, agent_id)
    if agent is None or not agent.is_active:
        raise AuthenticationError("Invalid credentials or inactive agent.")
    if not verify_secret(client_secret, agent.client_secret_hash):
        raise AuthenticationError("Invalid credentials or inactive agent.")

    token, expires_in = create_access_token(
        agent_id=agent.id,
        jwt_secret=settings.JWT_SECRET,
        expires_minutes=settings.JWT_EXPIRES_MINUTES,
    )
    return TokenResponse(access_token=token, expires_in=expires_in)
