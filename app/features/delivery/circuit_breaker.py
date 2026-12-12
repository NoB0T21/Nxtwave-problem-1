import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class CircuitState(StrEnum):
    """Per-agent webhook circuit breaker states."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass
class _AgentCircuit:
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    opened_at: float = 0.0
    half_open_in_flight: bool = False


class CircuitBreakerRegistry:
    """In-memory per-agent circuit breaker with cooldown and half-open probe."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._circuits: dict[uuid.UUID, _AgentCircuit] = {}

    def get_state(self, agent_id: uuid.UUID) -> CircuitState:
        circuit = self._circuits.get(agent_id)
        if circuit is None:
            return CircuitState.CLOSED
        if (
            circuit.state == CircuitState.OPEN
            and (self._clock() - circuit.opened_at) >= self.cooldown_seconds
        ):
            circuit.state = CircuitState.HALF_OPEN
            circuit.half_open_in_flight = False
        return circuit.state

    def allow_request(self, agent_id: uuid.UUID) -> bool:
        state = self.get_state(agent_id)
        circuit = self._circuits.setdefault(agent_id, _AgentCircuit())
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.OPEN:
            return False
        # HALF_OPEN: allow a single probe request
        if circuit.half_open_in_flight:
            return False
        circuit.half_open_in_flight = True
        return True

    def record_success(self, agent_id: uuid.UUID) -> None:
        circuit = self._circuits.setdefault(agent_id, _AgentCircuit())
        circuit.state = CircuitState.CLOSED
        circuit.consecutive_failures = 0
        circuit.opened_at = 0.0
        circuit.half_open_in_flight = False

    def record_failure(self, agent_id: uuid.UUID) -> None:
        circuit = self._circuits.setdefault(agent_id, _AgentCircuit())
        circuit.consecutive_failures += 1
        circuit.half_open_in_flight = False
        if (
            circuit.state == CircuitState.HALF_OPEN
            or circuit.consecutive_failures >= self.failure_threshold
        ):
            circuit.state = CircuitState.OPEN
            circuit.opened_at = self._clock()

