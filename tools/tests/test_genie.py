"""A preview has one billable session, even if the viewer or transport fails."""

import asyncio
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maps"))
import genie

sys.path.pop(0)


class Preview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ending = asyncio.Event()
        self.session = SimpleNamespace(
            receive=self.receive, send=AsyncMock(), cancel=AsyncMock(),
            complete=AsyncMock(side_effect=self.ending.set),
        )
        self.api = SimpleNamespace(
            create=AsyncMock(return_value=SimpleNamespace(id="world")), connect=self.connect,
            get=AsyncMock(), cancel=AsyncMock(),
        )
        self.viewer = AsyncMock()
        self.viewer.__aiter__.return_value = ["stop"]

    @asynccontextmanager
    async def connect(self, interaction, **_):
        self.assertEqual(interaction, "world")
        yield self.session

    async def receive(self):
        await self.ending.wait()
        # A buffered frame can arrive after the request to finish.
        yield SimpleNamespace(event_type="step.delta",
                              delta=SimpleNamespace(type="video", data="/9j/2Q=="))
        yield SimpleNamespace(event_type="interaction.completed")

    async def test_tail_and_receipt(self):
        await genie.preview(self.viewer, self.api, {})
        self.viewer.send.assert_awaited_once_with(b"\xff\xd8\xff\xd9")
        self.session.complete.assert_awaited_once()
        self.api.create.assert_awaited_once()
        self.api.cancel.assert_not_called()

    async def test_deadline_with_blocked_viewer(self):
        async def stalled(*_):
            await asyncio.Event().wait()

        self.viewer.__aiter__.side_effect = self.idle
        self.viewer.send.side_effect = stalled
        with patch.object(genie, "SECONDS", .05):
            await asyncio.wait_for(genie.preview(self.viewer, self.api, {}), 1)
        self.session.complete.assert_awaited_once()
        self.viewer.send.assert_awaited_once()
        self.api.create.assert_awaited_once()

    async def idle(self):
        await asyncio.Event().wait()
        yield "stop"

    async def test_lost_receipt_reconciles_only_original_interaction(self):
        async def disconnect():
            await self.ending.wait()
            raise ConnectionError
            yield

        self.session.receive = disconnect
        self.api.get.return_value = SimpleNamespace(status="completed")
        await genie.preview(self.viewer, self.api, {})
        self.api.get.assert_awaited_once_with("world", include_input=False, api_version="v1beta")
        self.session.cancel.assert_not_called()
        self.api.cancel.assert_not_called()
        self.api.create.assert_awaited_once()

    async def test_failed_stop_cancels_without_restarting(self):
        self.session.complete.side_effect = ConnectionError
        self.api.get.return_value = SimpleNamespace(status="in_progress")
        with self.assertRaises(ConnectionError):
            await genie.preview(self.viewer, self.api, {})
        self.api.cancel.assert_awaited_once_with("world", api_version="v1beta")
        self.api.create.assert_awaited_once()
