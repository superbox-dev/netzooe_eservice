# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Helpers shared by the modules of the Netz OÖ eService integration."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from .const import MAX_PARALLEL_REQUESTS
from .const import SHORT_DEVICE_ID_PATTERN

if TYPE_CHECKING:
    import re
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterable


def short_device_id(device_id: str) -> str:
    """Return the short form of a meter point or energy community ID, e.g. for device names."""
    match: re.Match[str] | None = SHORT_DEVICE_ID_PATTERN.search(device_id)
    return match.group(1) if match else device_id


async def async_gather_limited[T](requests: Iterable[Callable[[], Awaitable[T]]], /) -> list[T]:
    """Run the requests concurrently, but at most MAX_PARALLEL_REQUESTS at the same time."""
    semaphore: asyncio.Semaphore = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

    # Create the coroutine only when the request starts, a task cancelled before it started
    # would otherwise leave the coroutine unawaited.
    async def limited(request: Callable[[], Awaitable[T]]) -> T:
        """Run a request as soon as the semaphore allows it."""
        async with semaphore:
            return await request()

    tasks: list[asyncio.Task[T]] = [asyncio.create_task(limited(request)) for request in requests]

    try:
        return await asyncio.gather(*tasks)
    finally:
        # If a request fails, cancel the remaining ones (e.g. no further logins with rejected credentials).
        for task in tasks:
            task.cancel()
