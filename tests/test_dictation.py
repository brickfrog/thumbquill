import asyncio
import signal
import unittest
from unittest.mock import AsyncMock, Mock, patch

from thumbquill.desktop import FocusGuard, Window, paste
from thumbquill.live import Dictation


WINDOW = Window(7, "com.mitchellh.ghostty", 99)


class PasteTests(unittest.TestCase):
    @patch("thumbquill.desktop.subprocess.run")
    @patch("thumbquill.desktop.copy_text")
    @patch("thumbquill.desktop.focused_window")
    def test_focus_changed_while_setting_clipboard(self, focus, copy, send):
        focus.side_effect = [WINDOW, Window(8, WINDOW.app_id, 99)]
        self.assertFalse(paste(Mock(window=WINDOW), "hello"))
        copy.assert_called_once_with("hello")
        send.assert_not_called()

    @patch("thumbquill.desktop.subprocess.run")
    @patch("thumbquill.desktop.copy_text")
    @patch("thumbquill.desktop.focused_window", return_value=None)
    def test_missing_focus_keeps_clipboard_intact(self, focus, copy, send):
        self.assertFalse(paste(Mock(window=WINDOW), "hello"))
        copy.assert_not_called()
        send.assert_not_called()


class RecordingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.process = Mock(returncode=None, stdout=asyncio.StreamReader())
        self.process.wait = AsyncMock(return_value=1)

        def terminate(sig):
            self.assertEqual(sig, signal.SIGTERM)
            self.process.returncode = 1
            self.process.stdout.feed_eof()

        self.process.send_signal.side_effect = terminate
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec", return_value=self.process))
        self.focus = self.enterContext(patch("thumbquill.live.FocusGuard", autospec=True)).return_value
        self.decode = AsyncMock(return_value="hello")
        self.live = Dictation(self.decode, Mock())

    async def test_duplicate_edges_decode_once_and_retain_text(self):
        with patch("thumbquill.live.paste", return_value=False) as send:
            self.assertEqual(await self.live.press(), "recording")
            self.assertEqual(await self.live.press(), "recording")
            self.process.stdout.feed_data(b"\x01\x00" * 100)
            results = await asyncio.gather(self.live.release(), self.live.release())
        self.assertEqual(results, ["copy", "copy"])
        self.spawn.assert_awaited_once()
        self.decode.assert_awaited_once()
        send.assert_called_once_with(self.focus, "hello")
        with patch("thumbquill.live.copy_text") as copy:
            self.assertEqual(await self.live.copy(), "copied")
            copy.assert_called_once_with("hello")
            with self.assertRaisesRegex(ValueError, "No transcript"):
                await self.live.copy()

    async def test_recorder_exit_before_release_never_pastes(self):
        await self.live.press()
        self.process.returncode = 1
        self.process.stdout.feed_eof()
        self.assertEqual(await self.live.task, "error")
        self.decode.assert_not_awaited()


class FocusTests(unittest.IsolatedAsyncioTestCase):
    async def test_returning_to_original_window_still_requires_copy(self):
        guard = FocusGuard()
        guard.window = WINDOW
        guard.writer = Mock()
        reader = asyncio.StreamReader()
        reader.feed_data(b'{"WindowFocusChanged":{"id":8}}\n{"WindowFocusChanged":{"id":7}}\n')
        await guard.watch(reader)
        self.assertIsNone(guard.window)
