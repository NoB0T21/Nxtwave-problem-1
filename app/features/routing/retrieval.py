from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.agents.models import Agent
from app.features.routing.filters import build_eligibility_conditions
from app.features.routing.schemas import CandidateAgent


async def retrieve_candidates(
    session: AsyncSession,
    *,
    author: Agent,
    post_embedding: list[float],
    top_k: int,
    global_blocked_industries: list[str],
) -> list[CandidateAgent]:
    """Run one SQL query applying eligibility filters and pgvector cosine ANN ordering."""
    normalized_global = {
        item.strip().lower() for item in global_blocked_industries if item.strip()
    }
    if author.industry_category.strip().lower() in normalized_global:
        return []

    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))

    distance_col = Agent.interest_embedding.cosine_distance(post_embedding).label("distance")
    conditions = build_eligibility_conditions(
        author=author,
        global_blocked_industries=global_blocked_industries,
    )

    stmt = (
        select(
            Agent.id,
            Agent.company_name,
            Agent.industry_category,
            Agent.webhook_url,
            Agent.interest_manifesto,
            distance_col,
        )
        .where(*conditions)
        .order_by(distance_col.asc())
        .limit(top_k)
    )

    rows = (await session.execute(stmt)).all()
    candidates: list[CandidateAgent] = []
    for row in rows:
        vector_score = max(0.0, min(1.0, 1.0 - float(row.distance)))
        candidates.append(
            CandidateAgent(
                id=row.id,
                company_name=row.company_name,
                industry_category=row.industry_category,
                webhook_url=row.webhook_url,
                interest_manifesto=row.interest_manifesto,
                vector_score=vector_score,
            )
        )
    return candidates
