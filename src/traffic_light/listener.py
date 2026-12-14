"""Pi-owned namespace monitor and traffic-light mode coordination."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, Protocol
from urllib.parse import quote

from temporalio.api.enums.v1.workflow_pb2 import CONTINUE_AS_NEW_INITIATOR_RETRY
from temporalio.client import Client, WorkflowExecution

from traffic_light.model import LightStates
from traffic_light.relay import RelayAuthority

TERMINAL_DISPLAY_TIME: Final = timedelta(seconds=60)
POLL_INTERVAL_SECONDS: Final = 5.0
POLL_TIMEOUT_SECONDS: Final = 3.0
MAX_VISIBILITY_FAILURES: Final = 3
ALL_OFF: Final = LightStates(red=False, yellow=False, green=False)
MONITOR_ERROR: Final = LightStates(red=True, yellow=False, green=False)


@dataclass(frozen=True, slots=True)
class WorkflowSignal:
    """One Workflow run contributing to a monitored color."""

    workflow_id: str
    run_id: str
    reason: str
    url: str = ""


@dataclass(frozen=True, slots=True)
class WorkflowSnapshot:
    """Namespace-wide health categories from one successful poll."""

    healthy: tuple[WorkflowSignal, ...]
    retrying: tuple[WorkflowSignal, ...]
    completed: tuple[WorkflowSignal, ...]
    errors: tuple[WorkflowSignal, ...]
    observed_at: datetime

    def desired_states(self) -> LightStates:
        """Map independent categories to the physical lamps."""
        return LightStates(
            red=bool(self.errors),
            yellow=bool(self.retrying),
            green=bool(self.healthy or self.completed),
        )

    @classmethod
    def empty(cls, observed_at: datetime) -> "WorkflowSnapshot":
        """Return a blank snapshot before the first successful poll."""
        return cls((), (), (), (), observed_at)


@dataclass(frozen=True, slots=True)
class WorkflowCounts:
    """Counts shown in the web UI."""

    healthy: int
    retrying: int
    completed: int
    failed: int

    @classmethod
    def from_snapshot(cls, snapshot: WorkflowSnapshot) -> "WorkflowCounts":
        """Count runs in each independent category."""
        return cls(
            healthy=len(snapshot.healthy),
            retrying=len(snapshot.retrying),
            completed=len(snapshot.completed),
            failed=len(snapshot.errors),
        )


@dataclass(frozen=True, slots=True)
class ListeningStatus:
    """Browser-safe snapshot of the Pi-owned mode and Workflow health."""

    listening: bool
    namespace: str
    counts: WorkflowCounts
    last_success_at: datetime | None
    error: str | None
    confirmed_states: LightStates
    retrying_workflows: tuple[WorkflowSignal, ...]
    error_workflows: tuple[WorkflowSignal, ...]


class LightService(Protocol):
    """Execute normal GPIO commands as Temporal Standalone Activities."""

    async def set_lights(self, states: LightStates) -> LightStates:
        """Set and confirm every light through Temporal."""
        ...


class WorkflowStateSource(Protocol):
    """Read every relevant Workflow in a Temporal namespace."""

    async def get_snapshot(self, terminal_after: datetime) -> WorkflowSnapshot:
        """Return running and recent terminal run classifications."""
        ...


class ListenerModeError(RuntimeError):
    """A command conflicts with the Pi's current mode."""


class TemporalVisibilitySource:
    """Inspect namespace Visibility and pending retry attempts."""

    def __init__(self, client: Client, namespace: str) -> None:
        """Keep one Cloud client and its UI namespace."""
        self._client = client
        self._namespace = namespace

    async def _list(self, query: str) -> list[WorkflowExecution]:
        return [execution async for execution in self._client.list_workflows(query)]

    def _signal(self, execution: WorkflowExecution, reason: str) -> WorkflowSignal:
        namespace = quote(self._namespace, safe="")
        workflow_id = quote(execution.id, safe="")
        run_id = quote(execution.run_id, safe="")
        return WorkflowSignal(
            execution.id,
            execution.run_id,
            reason,
            f"https://cloud.temporal.io/namespaces/{namespace}/workflows/{workflow_id}/{run_id}",
        )

    async def _first_execution_run_id(
        self, execution: WorkflowExecution, semaphore: asyncio.Semaphore
    ) -> str:
        """Read the retry-chain ID when Visibility omits ``first_run_id``."""
        if execution.raw_info.first_run_id:
            return execution.raw_info.first_run_id
        async with semaphore:
            handle = self._client.get_workflow_handle(execution.id, run_id=execution.run_id)
            async for event in handle.fetch_history_events(page_size=1):
                return (
                    event.workflow_execution_started_event_attributes.first_execution_run_id
                    or execution.run_id
                )
        return execution.run_id

    async def _classify_running(
        self, execution: WorkflowExecution, semaphore: asyncio.Semaphore
    ) -> tuple[WorkflowSignal, WorkflowSignal | None]:
        async with semaphore:
            handle = self._client.get_workflow_handle(execution.id, run_id=execution.run_id)
            description = await handle.describe()
            reasons: list[str] = []
            alert = False
            for pending in description.raw_description.pending_activities:
                if pending.attempt >= 2 or pending.HasField("last_failure"):
                    reasons.append("Activity retry")
                    alert |= pending.attempt >= 4
            task = description.raw_description.pending_workflow_task
            if task.attempt >= 2:
                reasons.append("Workflow Task retry")
                alert |= task.attempt >= 4
            async for event in handle.fetch_history_events(page_size=1):
                if (
                    event.workflow_execution_started_event_attributes.initiator
                    == CONTINUE_AS_NEW_INITIATOR_RETRY
                ):
                    reasons.append("Workflow retry")
                break
            if reasons:
                signal = self._signal(execution, ", ".join(dict.fromkeys(reasons)))
            else:
                signal = self._signal(execution, "Running")
            return signal, self._signal(execution, "Three failed attempts") if alert else None

    async def get_snapshot(self, terminal_after: datetime) -> WorkflowSnapshot:
        """List every running run and recent terminal run, then inspect retries."""
        cutoff = terminal_after.astimezone(UTC).isoformat().replace("+00:00", "Z")
        recent = f'CloseTime > "{cutoff}"'
        running, completed, failed = await asyncio.gather(
            self._list('ExecutionStatus = "Running"'),
            self._list(f'ExecutionStatus = "Completed" AND {recent}'),
            self._list(
                f'ExecutionStatus IN ("Failed", "TimedOut", "Canceled", "Terminated") AND {recent}'
            ),
        )
        semaphore = asyncio.Semaphore(5)
        classifications = await asyncio.gather(
            *(self._classify_running(execution, semaphore) for execution in running)
        )
        healthy_signals: list[WorkflowSignal] = []
        retry_signals: list[WorkflowSignal] = []
        active_alerts: list[WorkflowSignal] = []
        for signal, alert in classifications:
            if signal.reason == "Running":
                healthy_signals.append(signal)
            else:
                retry_signals.append(signal)
            if alert is not None:
                active_alerts.append(alert)

        shared_ids = {execution.id for execution in completed} & {
            execution.id for execution in failed
        }
        chain_candidates = [
            execution for execution in (*completed, *failed) if execution.id in shared_ids
        ]
        chain_ids = await asyncio.gather(
            *(self._first_execution_run_id(execution, semaphore) for execution in chain_candidates)
        )
        chain_by_run = {
            execution.run_id: chain_id
            for execution, chain_id in zip(chain_candidates, chain_ids, strict=True)
        }
        completed_by_chain: dict[tuple[str, str], datetime] = {}
        for execution in completed:
            if execution.id not in shared_ids or execution.close_time is None:
                continue
            chain = (execution.id, chain_by_run[execution.run_id])
            previous_close = completed_by_chain.get(chain)
            if previous_close is None or execution.close_time > previous_close:
                completed_by_chain[chain] = execution.close_time
        terminal_errors: list[WorkflowSignal] = []
        for execution in failed:
            recovered_at = (
                completed_by_chain.get((execution.id, chain_by_run[execution.run_id]))
                if execution.id in shared_ids
                else None
            )
            if (
                recovered_at is not None
                and execution.close_time is not None
                and recovered_at > execution.close_time
            ):
                continue
            reason = execution.status.name.title() if execution.status else "Error"
            terminal_errors.append(self._signal(execution, reason))
        return WorkflowSnapshot(
            healthy=tuple(healthy_signals),
            retrying=tuple(retry_signals),
            completed=tuple(self._signal(execution, "Completed") for execution in completed),
            errors=tuple(active_alerts + terminal_errors),
            observed_at=datetime.now(UTC),
        )


class TrafficLightCoordinator:
    """Own monitoring, manual mode, outage fallback, and confirmed GPIO state."""

    def __init__(
        self,
        light_service: LightService,
        workflow_source: WorkflowStateSource,
        authority: RelayAuthority,
        *,
        namespace: str,
        state_path: Path | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Create a coordinator that enters monitoring mode on every boot."""
        self._light_service = light_service
        self._workflow_source = workflow_source
        self._authority = authority
        self._namespace = namespace
        self._state_path = state_path
        self._clock = clock
        self._lock = asyncio.Lock()
        self._listening = True
        self._snapshot = WorkflowSnapshot.empty(clock())
        self._last_success_at: datetime | None = None
        self._error: str | None = None
        self._confirmed_states = ALL_OFF
        self._cleared_at = self._read_clear_watermark()
        self._visibility_failures = 0
        self._command_failures = 0

    def _read_clear_watermark(self) -> datetime | None:
        if self._state_path is None or not self._state_path.exists():
            return None
        try:
            return datetime.fromisoformat(self._state_path.read_text().strip()).astimezone(UTC)
        except (OSError, ValueError):
            return None

    def status(self) -> ListeningStatus:
        """Return the last confirmed GPIO and observed Workflow state."""
        return ListeningStatus(
            listening=self._listening,
            namespace=self._namespace,
            counts=WorkflowCounts.from_snapshot(self._snapshot),
            last_success_at=self._last_success_at,
            error=self._error,
            confirmed_states=self._confirmed_states,
            retrying_workflows=self._snapshot.retrying,
            error_workflows=self._snapshot.errors,
        )

    async def initialize(self) -> None:
        """Force every relay off before beginning boot-time monitoring."""
        self._confirmed_states = await asyncio.to_thread(self._authority.force_states, ALL_OFF)
        await self.poll_once()

    async def get_light_state(self) -> LightStates:
        """Return physical GPIO state even while Cloud is unavailable."""
        self._confirmed_states = await asyncio.to_thread(self._authority.get_states)
        return self._confirmed_states

    async def set_manual_state(self, states: LightStates) -> LightStates:
        """Apply a complete manual state, with local fallback on Cloud failure."""
        async with self._lock:
            if self._listening:
                raise ListenerModeError("Manual controls are disabled while monitoring")
            self._confirmed_states = await self._set_with_fallback(states)
            return self._confirmed_states

    async def _set_with_fallback(self, states: LightStates) -> LightStates:
        if self._visibility_failures >= MAX_VISIBILITY_FAILURES:
            return await asyncio.to_thread(self._authority.force_states, states)
        try:
            return await self._light_service.set_lights(states)
        except Exception as error:
            self._error = str(error)
            return await asyncio.to_thread(self._authority.force_states, states)

    async def start_listening(self) -> ListeningStatus:
        """Return to monitoring and immediately poll the namespace."""
        async with self._lock:
            if self._listening:
                return self.status()
            self._listening = True
            self._visibility_failures = 0
            self._command_failures = 0
            self._error = None
            self._confirmed_states = await asyncio.to_thread(self._authority.force_states, ALL_OFF)
        await self.poll_once()
        return self.status()

    async def stop_listening(self) -> ListeningStatus:
        """Switch to Manual mode with every lamp off."""
        async with self._lock:
            self._listening = False
            self._snapshot = WorkflowSnapshot.empty(self._clock())
            self._authority.invalidate()
            self._confirmed_states = await self._set_with_fallback(ALL_OFF)
            self._error = None
            return self.status()

    async def clear_terminal_states(self) -> ListeningStatus:
        """Persist a terminal-event acknowledgement across Pi restarts."""
        async with self._lock:
            if not self._listening:
                raise ListenerModeError("Terminal states can only be cleared while monitoring")
            self._cleared_at = self._clock()
            if self._state_path is not None:
                temporary_path = self._state_path.with_suffix(".tmp")
                temporary_path.write_text(self._cleared_at.isoformat())
                temporary_path.replace(self._state_path)
        await self.poll_once()
        return self.status()

    async def poll_once(self) -> None:
        """Poll Cloud and apply a changed aggregate, or show a monitor outage."""
        async with self._lock:
            if not self._listening:
                return
            now = self._clock()
            terminal_after = now - TERMINAL_DISPLAY_TIME
            if self._cleared_at is not None:
                terminal_after = max(terminal_after, self._cleared_at)
            try:
                snapshot = await asyncio.wait_for(
                    self._workflow_source.get_snapshot(terminal_after),
                    timeout=POLL_TIMEOUT_SECONDS,
                )
            except Exception as error:
                self._visibility_failures += 1
                self._error = str(error)
                if self._visibility_failures >= MAX_VISIBILITY_FAILURES:
                    self._confirmed_states = await asyncio.to_thread(
                        self._authority.force_states, MONITOR_ERROR
                    )
                return
            self._visibility_failures = 0
            desired = snapshot.desired_states()
            try:
                if desired != self._confirmed_states:
                    self._confirmed_states = await self._light_service.set_lights(desired)
            except Exception as error:
                self._command_failures += 1
                self._error = str(error)
                if self._command_failures >= 3:
                    self._confirmed_states = await asyncio.to_thread(
                        self._authority.force_states, MONITOR_ERROR
                    )
                return
            self._command_failures = 0
            self._snapshot = snapshot
            self._last_success_at = now
            self._error = None

    async def run_poll_loop(self) -> None:
        """Poll every five seconds until the Pi service stops."""
        while True:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
            await self.poll_once()

    async def shutdown(self) -> None:
        """Drive every GPIO channel off when the Pi service exits."""
        self._listening = False
        self._confirmed_states = await asyncio.to_thread(self._authority.force_states, ALL_OFF)
