import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.agents.models import Agent


class AgentRepository:
    """Persistence operations for Agent records."""

    async def create(self, session: AsyncSession, agent: Agent) -> Agent:
        session.add(agent)
        await session.commit()
        await session.refresh(agent)
        return agent

    async def get_by_id(self, session: AsyncSession, agent_id: uuid.UUID) -> Agent | None:
        result = await session.execute(select(Agent).where(Agent.id == agent_id))
        return result.scalar_one_or_none()
