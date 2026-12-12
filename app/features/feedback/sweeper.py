import asyncio
import logging
import signal
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import async_session_factory, engine
from app.core.logging import configure_logging
from app.features.routing.models import RoutingLog, RoutingStatus

logger = logging.getLogger(__name__)


async def sweep_ignored_logs(
    session: AsyncSession,
    *,
    engagement_window_hours: int,
    now: datetime | None = None,
) -> int:
    """Mark stale NOTIFIED routing logs as IGNORED after the engagement window."""
    current_time = now or datetime.now(UTC)
    cutoff = current_time - timedelta(hours=engagement_window_hours)

    stmt = (
        update(RoutingLog)
        .where(
            RoutingLog.status == RoutingStatus.NOTIFIED.value,
            func.coalesce(RoutingLog.delivered_at, RoutingLog.created_at) <= cutoff,
        )
        .values(status=RoutingStatus.IGNORED.value)
    )
    result = await session.execute(stmt)
    await session.commit()
    updated = int(result.rowcount or 0)
    if updated > 0:
        logger.info("Marked %d stale routing logs as IGNORED (cutoff=%s)", updated, cutoff)
    return updated


async def run_sweeper_worker(interval_seconds: float = 300.0) -> None:
    """Periodically sweep stale NOTIFIED logs until interrupted."""
    configure_logging()
    settings = get_settings()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    logger.info(
        "Sweeper worker started (window=%dh, interval=%.0fs).",
        settings.ENGAGEMENT_WINDOW_HOURS,
        interval_seconds,
    )
    try:
        while not stop_event.is_set():
            try:
                async with async_session_factory() as session:
                    await sweep_ignored_logs(
                        session,
                        engagement_window_hours=settings.ENGAGEMENT_WINDOW_HOURS,
                    )
            except Exception:
                logger.exception("Error in sweeper worker loop")

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
            except TimeoutError:
                pass
    finally:
        await engine.dispose()
        logger.info("Sweeper worker stopped.")
