"""Shared cancellation/deadline waits for public and Worker file transports."""

from __future__ import annotations

import asyncio
import contextlib
import time

from ..workers.agent import _file_io
from .contracts import IDLE_TIMEOUT_SECONDS, FilesError


async def guarded(make_awaitable, operation, *, idle_deadline=None, cancel_on_task_cancel=True):
    """Cancel stalled body/send waits promptly on Stop without abandoning owned I/O."""
    if idle_deadline is None:
        idle_deadline = time.monotonic() + IDLE_TIMEOUT_SECONDS
    await _file_io(operation.check, on_cancel=operation.cancel.set)
    if min(idle_deadline, operation.deadline) <= time.monotonic():
        operation.cancel.set()
        raise FilesError(504, "transfer_timeout")
    task = asyncio.ensure_future(make_awaitable())
    try:
        while True:
            remaining = min(idle_deadline, operation.deadline) - time.monotonic()
            if remaining <= 0:
                operation.cancel.set()
                raise FilesError(504, "transfer_timeout")
            done, _ = await asyncio.wait({task}, timeout=min(0.25, remaining))
            if done:
                return task.result()
            await _file_io(operation.check, on_cancel=operation.cancel.set)
    except asyncio.CancelledError:
        if cancel_on_task_cancel:
            operation.cancel.set()
        raise
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
