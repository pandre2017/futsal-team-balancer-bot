"""Offline checks for on-demand roster updates from each configured source."""

import importlib.util
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


class UpdateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        spec = importlib.util.spec_from_file_location(
            "balancer", Path(__file__).with_name("team-balancer-bot.py"))
        self.bot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bot)
        self.bot.WHITELISTED_CHAT_IDS = [42]
        self.original = [self.bot.Player("old", "Old Player", 1.0)]
        self.bot.PLAYERS_LIST = self.original
        self.reply = AsyncMock()
        self.update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=42),
            message=SimpleNamespace(reply_text=self.reply))

    async def test_csv_update_replaces_scores_and_aliases(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "players.csv"
            path.write_text('Name,Aliases,Avg Score\nJohn Doe,"john, jdoe",4.75\n')
            load_csv = self.bot.load_players
            with patch.dict(os.environ, {"PLAYERS_SOURCE": "csv"}), \
                    patch.object(self.bot, "load_players", side_effect=lambda: load_csv(path)):
                await self.bot.update_command(self.update, None)
        self.assertIsNot(self.bot.PLAYERS_LIST, self.original)
        player = self.bot.find_player("jdoe")
        self.assertEqual(player.score, 4.75)
        self.assertIsNone(self.bot.find_player("old"))
        self.reply.assert_awaited_once_with("Updated 1 player from CSV.")

    async def test_sheets_update_uses_current_source_and_numeric_scores(self):
        rows = [["Name", "Alias", "Avg Score"], ["Jane Doe", "jane", 4.125]]
        with patch.dict(os.environ, {"PLAYERS_SOURCE": "google_sheets"}), \
                patch.object(self.bot, "read_google_sheet", return_value={"values": rows}) as read, \
                patch.object(self.bot, "load_players") as csv_loader:
            await self.bot.update_command(self.update, None)
        read.assert_called_once()
        csv_loader.assert_not_called()
        self.assertEqual(self.bot.find_player("jane").score, 4.125)
        self.reply.assert_awaited_once_with("Updated 1 player from Google Sheets.")

    async def test_invalid_roster_preserves_existing_data(self):
        rows = [["Name", "Aliases", "Avg Score"], ["Jane", "jane", "invalid"]]
        with patch.dict(os.environ, {"PLAYERS_SOURCE": "google_sheets"}), \
                patch.object(self.bot, "read_google_sheet", return_value={"values": rows}):
            await self.bot.update_command(self.update, None)
        self.assertIs(self.bot.PLAYERS_LIST, self.original)
        self.assertIn("unchanged", self.reply.await_args.args[0])

    async def test_connection_failure_does_not_expose_details(self):
        with patch.object(self.bot, "load_roster", side_effect=RuntimeError("private credential value")):
            await self.bot.update_command(self.update, None)
        self.assertIs(self.bot.PLAYERS_LIST, self.original)
        self.assertNotIn("private credential value", self.reply.await_args.args[0])

    async def test_unapproved_chat_cannot_read_or_change_roster(self):
        self.update.effective_chat.id = 99
        with patch.object(self.bot, "load_roster") as load:
            await self.bot.update_command(self.update, None)
        load.assert_not_called()
        self.reply.assert_not_awaited()
        self.assertIs(self.bot.PLAYERS_LIST, self.original)

    async def test_command_registered_in_polling_and_webhook_modes(self):
        self.bot.BOT_TOKEN = "123:test"
        for webhook in (False, True):
            app = self.bot.build_application(webhook=webhook)
            handlers = [handler for group in app.handlers.values() for handler in group]
            self.assertTrue(any("update" in handler.commands and
                                handler.callback == self.bot.update_command
                                for handler in handlers))


if __name__ == "__main__":
    unittest.main()
