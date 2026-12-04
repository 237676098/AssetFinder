import asyncio

import pytest

from assetfinder.core.events import EventBus


@pytest.mark.asyncio
async def test_sse_event_format():
    bus = EventBus()
    bus.bind_loop(asyncio.get_running_loop())
    stream = bus.stream()
    task = asyncio.create_task(stream.__anext__())
    await asyncio.sleep(0.01)
    bus.publish("index_progress", {"done": 1})
    event = await asyncio.wait_for(task, timeout=1)
    assert event == {"type": "index_progress", "data": {"done": 1}}
    await stream.aclose()