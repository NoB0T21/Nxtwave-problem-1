import uuid

from pydantic import BaseModel


class DeliveryJob(BaseModel):
    """Stream message payload for an outbound webhook delivery job."""

    routing_log_id: uuid.UUID
    post_id: uuid.UUID
    target_agent_id: uuid.UUID
    event_id: str

