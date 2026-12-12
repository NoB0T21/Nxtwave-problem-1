import logging
import uuid

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.redis import publish_stream_event
from app.features.agents.models import Agent
from app.features.embeddings import Embedder
from app.features.moderation import ModerationService, apply_moderation_to_post
from app.features.posts.models import Post, PostStatus
from app.features.routing.models import RoutingLog, RoutingStatus
from app.features.routing.rerank import Reranker, RerankError
from app.features.routing.retrieval import retrieve_candidates
from app.features.routing.schemas import CandidateAgent, RoutingResult

logger = logging.getLogger(__name__)

DELIVERIES_PENDING_STREAM = "deliveries.pending"


def _select_recipients(
    candidates: list[CandidateAgent],
    rerank_scores: dict[int, float],
    *,
    threshold: float,
    max_notifications: int,
) -> list[tuple[CandidateAgent, float | None]]:
    scored: list[tuple[CandidateAgent, float]] = []
    for idx, candidate in enumerate(candidates):
        score = rerank_scores.get(idx)
        if score is not None and score >= threshold:
            scored.append((candidate, score))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [(cand, score) for cand, score in scored[:max_notifications]]


async def route_post(
    session: AsyncSession,
    redis: Redis,
    *,
    post_id: uuid.UUID,
    embedder: Embedder,
    reranker: Reranker,
    moderation_service: ModerationService,
    settings: Settings,
    event_id: str | None = None,
) -> RoutingResult:
    """Execute moderation, embedding, SQL+vector retrieval, rerank, log insert, and enqueue."""
    post = (await session.execute(select(Post).where(Post.id == post_id))).scalar_one_or_none()
    if post is None:
        logger.warning("Post %s not found for routing (event_id=%s)", post_id, event_id)
        return RoutingResult(
            post_id=post_id,
            status="MISSING",
            notified_count=0,
            skipped_reason="post_not_found",
        )

    if post.status == PostStatus.REJECTED.value:
        return RoutingResult(
            post_id=post.id,
            status=PostStatus.REJECTED.value,
            notified_count=0,
            skipped_reason="already_rejected",
        )

    decision = await apply_moderation_to_post(session, post, moderation_service)
    if decision.flagged:
        return RoutingResult(
            post_id=post.id,
            status=PostStatus.REJECTED.value,
            notified_count=0,
            skipped_reason=decision.reason,
        )

    author = (
        await session.execute(select(Agent).where(Agent.id == post.author_agent_id))
    ).scalar_one_or_none()
    if author is None:
        logger.error("Author %s missing for post %s", post.author_agent_id, post.id)
        return RoutingResult(
            post_id=post.id,
            status=post.status,
            notified_count=0,
            skipped_reason="author_not_found",
        )

    query_text = f"{post.title}\n\n{post.content}"
    if post.post_embedding is None:
        post.post_embedding = await embedder.embed(query_text)

    candidates = await retrieve_candidates(
        session,
        author=author,
        post_embedding=list(post.post_embedding),
        top_k=settings.ROUTING_TOP_K,
        global_blocked_industries=settings.GLOBAL_BLOCKED_INDUSTRIES,
    )

    if not candidates:
        post.status = PostStatus.ROUTED.value
        await session.commit()
        return RoutingResult(
            post_id=post.id,
            status=PostStatus.ROUTED.value,
            notified_count=0,
        )

    selected: list[tuple[CandidateAgent, float | None]] = []
    try:
        rerank_results = await reranker.rerank(
            query=query_text,
            documents=[c.interest_manifesto for c in candidates],
        )
        scores_by_idx = {res.index: res.relevance_score for res in rerank_results}
        selected = _select_recipients(
            candidates,
            scores_by_idx,
            threshold=settings.ROUTING_RERANK_THRESHOLD,
            max_notifications=settings.ROUTING_MAX_NOTIFICATIONS,
        )
    except RerankError as exc:
        logger.error(
            "Reranker failed for post %s (event_id=%s): %s",
            post.id,
            event_id,
            exc,
        )
        if not settings.RERANK_FALLBACK_TO_VECTOR:
            post.status = PostStatus.ROUTED.value
            await session.commit()
            return RoutingResult(
                post_id=post.id,
                status=PostStatus.ROUTED.value,
                notified_count=0,
                skipped_reason="rerank_failed",
            )
        fallback_sorted = sorted(candidates, key=lambda c: c.vector_score, reverse=True)
        selected = [(cand, None) for cand in fallback_sorted[: settings.ROUTING_MAX_NOTIFICATIONS]]

    inserted_rows: list[tuple[uuid.UUID, uuid.UUID]] = []
    if selected:
        values = [
            {
                "id": uuid.uuid4(),
                "post_id": post.id,
                "target_agent_id": cand.id,
                "vector_score": cand.vector_score,
                "rerank_score": rerank_score,
                "status": RoutingStatus.NOTIFIED.value,
            }
            for cand, rerank_score in selected
        ]
        stmt = (
            pg_insert(RoutingLog)
            .values(values)
            .on_conflict_do_nothing(index_elements=["post_id", "target_agent_id"])
            .returning(RoutingLog.id, RoutingLog.target_agent_id)
        )
        inserted_rows = list((await session.execute(stmt)).all())

    post.status = PostStatus.ROUTED.value
    await session.commit()

    delivery_event_id = event_id or str(uuid.uuid4())
    for routing_log_id, target_agent_id in inserted_rows:
        await publish_stream_event(
            redis,
            DELIVERIES_PENDING_STREAM,
            {
                "routing_log_id": str(routing_log_id),
                "post_id": str(post.id),
                "target_agent_id": str(target_agent_id),
                "event_id": delivery_event_id,
            },
        )

    logger.info(
        "Routed post %s (event_id=%s): %d new notifications",
        post.id,
        delivery_event_id,
        len(inserted_rows),
    )
    return RoutingResult(
        post_id=post.id,
        status=PostStatus.ROUTED.value,
        notified_count=len(inserted_rows),
    )
