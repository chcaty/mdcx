import asyncio
import gc
import weakref

import pytest

from mdcx.models.log_buffer import LogBuffer


@pytest.mark.asyncio
async def test_uncollected_error_is_released_with_owner():
    async def record():
        assert not LogBuffer.error().get()
        LogBuffer.error().write("T38-069")
        return weakref.ref(LogBuffer.error())

    task = asyncio.create_task(record())
    error = await task
    assert error() is not None
    del task
    await asyncio.sleep(0)
    gc.collect()
    assert error() is None
    assert not LogBuffer.error().get()
