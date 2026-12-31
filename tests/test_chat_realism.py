"""Coverage for the chat-cadence layer: message splitting, reply anchoring, typing pace.

Run:  uv run python -m unittest tests.test_chat_realism -v

Olisar used to answer as one message, always carrying Discord's reply reference, with
the typing indicator held for however long the model took. Real Discord turns fragment
across 2-4 quick sends, the reply affordance is used to disambiguate rather than by
default, and typing tracks what got written. These lock in the parts of that which are
decidable without a live gateway.
"""

from __future__ import annotations

import asyncio
import contextlib
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from bot import replies
from bot.replies import STALE_ANCHOR, TYPING_MAX, TYPING_MIN, anchor_for, typing_seconds
from olisar.context import channel_note
from olisar.persona import (
    DEFAULT_TONE_NOTES,
    SPLIT_MARKER,
    SUPERSEDED_TONE_NOTES,
    refreshed_tone_notes,
    split_messages,
    strip_breaks,
)


def _msg(*, mid: int, channel_id: int = 10, author_id: int = 5, age: float = 0.0, dm: bool = False):
    """A stand-in for discord.Message with only what the helpers touch."""
    return SimpleNamespace(
        id=mid,
        guild=None if dm else SimpleNamespace(id=1),
        channel=SimpleNamespace(id=channel_id),
        author=SimpleNamespace(id=author_id),
        created_at=discord.utils.utcnow() - timedelta(seconds=age),
    )


def _bot(*, cached=(), user_id: int = 99):
    return SimpleNamespace(user=SimpleNamespace(id=user_id), cached_messages=list(cached))


class SplitMessagesTest(unittest.TestCase):
    def test_plain_text_is_one_message(self) -> None:
        self.assertEqual(split_messages("just a reply"), ["just a reply"])

    def test_marker_splits_and_strips(self) -> None:
        self.assertEqual(
            split_messages(f"lancia delta {SPLIT_MARKER}  best one ever "),
            ["lancia delta", "best one ever"],
        )

    def test_extra_breaks_collapse_into_the_last_piece(self) -> None:
        """A model asking for eight bubbles doesn't get to flood the channel."""
        pieces = split_messages(SPLIT_MARKER.join("abcdefgh"))
        self.assertEqual(len(pieces), 3)
        self.assertEqual(pieces[:2], ["a", "b"])
        self.assertEqual(pieces[2], "c\nd\ne\nf\ng\nh")

    def test_empty_pieces_are_dropped(self) -> None:
        self.assertEqual(split_messages(f"{SPLIT_MARKER}hi{SPLIT_MARKER}{SPLIT_MARKER}"), ["hi"])

    def test_blank_input_sends_nothing(self) -> None:
        self.assertEqual(split_messages("   "), [])
        self.assertEqual(split_messages(""), [])

    def test_a_blank_line_breaks_like_the_marker(self) -> None:
        """The model reaches for a blank line instead of the marker often enough to
        matter: about one live reply in five arrived as a single message with a gap in it
        rather than as the two messages it had written. Nothing was leaking the marker
        unparsed — it simply wasn't written, so both separators are honoured."""
        self.assertEqual(
            split_messages("not sure, didn't catch it\n\nlet me check the queue"),
            ["not sure, didn't catch it", "let me check the queue"],
        )

    def test_a_whitespace_only_line_counts_as_blank(self) -> None:
        self.assertEqual(split_messages("first\n \nsecond"), ["first", "second"])

    def test_a_single_newline_breaks_like_the_marker(self) -> None:
        """The shape production sent in October: two beats on two lines, which members got
        as one message with a line break in it."""
        self.assertEqual(
            split_messages("cursed 😭\nthe eyes are a perfect match though"),
            ["cursed 😭", "the eyes are a perfect match though"],
        )

    def test_an_asterisk_correction_is_its_own_message(self) -> None:
        self.assertEqual(
            split_messages("nope, per server\n*per install"), ["nope, per server", "*per install"]
        )

    def test_a_list_stays_in_one_message(self) -> None:
        for body in (
            "1. ButterSauce\n2. Wasted_Monsta\n3. GCRFT123",
            "- mining\n- salvage",
            "*   **Pilot:** two S4\n*   **Turret:** two S3",
            "• one\n• two",
        ):
            with self.subTest(body=body):
                self.assertEqual(split_messages(body), [body])

    def test_a_list_after_its_lead_in_stays_together(self) -> None:
        body = "the options are:\n1. mining\n2. combat"
        self.assertEqual(split_messages(body), [body])

    def test_a_line_ending_in_a_colon_keeps_what_it_introduces(self) -> None:
        body = "the ranks above you:\ncommander and captain"
        self.assertEqual(split_messages(body), [body])

    def test_a_quote_stays_with_the_answer_to_it(self) -> None:
        body = "> what's the best ship\nthe carrack, no contest"
        self.assertEqual(split_messages(body), [body])

    def test_more_lines_than_a_reply_may_arrive_in_stay_whole(self) -> None:
        """Four lines is a block of writing, like steps or a verse, not four beats."""
        body = "roses are red\nquantum is slow\nmy ship is in pieces\nand so is my cargo"
        self.assertEqual(split_messages(body), [body])

    def test_lines_split_within_each_blank_line_paragraph(self) -> None:
        self.assertEqual(
            split_messages("mid honestly\n\nthe ttk change\nis the only good bit"),
            ["mid honestly", "the ttk change", "is the only good bit"],
        )

    def test_a_structured_paragraph_stays_whole_beside_split_ones(self) -> None:
        self.assertEqual(
            split_messages("here you go\n\n- mining\n- salvage"),
            ["here you go", "- mining\n- salvage"],
        )

    def test_a_fenced_code_block_is_never_split(self) -> None:
        """Code routinely contains blank lines, and a snippet delivered as three messages
        is unusable."""
        fence = "`" * 3
        body = f"try this:\n{fence}\nx = 1\n\ny = 2\n{fence}"
        self.assertEqual(split_messages(body), [body])

    def test_an_emoji_jammed_against_a_word_breaks_there(self) -> None:
        """Production sent this as one message on 2026-11-15."""
        self.assertEqual(
            split_messages("forgot you were the expert on yellow dustballs 💀could swear nyx had that tint"),
            ["forgot you were the expert on yellow dustballs 💀", "could swear nyx had that tint"],
        )

    def test_an_emoji_with_a_space_after_it_stays_in_its_line(self) -> None:
        self.assertEqual(split_messages("💀 that skeleton speaks"), ["💀 that skeleton speaks"])
        self.assertEqual(split_messages("🇺🇸USA"), ["🇺🇸USA"])

    def test_a_jammed_emoji_in_a_list_or_code_stays_put(self) -> None:
        self.assertEqual(split_messages("- a 💀b\n- c"), ["- a 💀b\n- c"])
        fence = "`" * 3
        self.assertEqual(split_messages(f"{fence}\nx = '💀a'\n{fence}"), [f"{fence}\nx = '💀a'\n{fence}"])

    def test_an_emoji_that_belongs_to_the_next_word_stays_with_it(self) -> None:
        for body in (
            "ask in #💬general",
            "ask in 🤖bot-commands",
            "go read #💀deaths first",
            "the 💬general channel is better",
            "that was so ✨special✨",
            "that was so 😎cool😎 of you",
            "that was 😎very cool😎 of you",
            "ok ||💀snape dies||",
            "nah ||he 💀dies|| lol",
            "[📖docs](https://x.y)",
            "see [the 😭saddest docs](https://x.y)",
            "`🔥fire`",
            "run `echo 💀could swear` now",
            "that's **so 😭sad** honestly",
            "gg ★Nova",
            "gg 💀Reaper",
            "ask dark💀knight about it",
            "💀could swear nyx had that",
            "🎉Game night is on friday",
        ):
            with self.subTest(body=body):
                self.assertEqual(split_messages(body), [body])

    def test_a_jammed_face_breaks_before_an_i(self) -> None:
        self.assertEqual(split_messages("oh no 💀I forgot"), ["oh no 💀", "I forgot"])

    def test_marker_and_blank_lines_combine(self) -> None:
        self.assertEqual(split_messages("a[[break]]b\n\nc"), ["a", "b", "c"])

    def test_strip_breaks_folds_to_one_body(self) -> None:
        self.assertEqual(strip_breaks(f"one{SPLIT_MARKER}two{SPLIT_MARKER}three"), "one\ntwo\nthree")
        self.assertNotIn(SPLIT_MARKER, strip_breaks(f"a{SPLIT_MARKER}b"))

    def test_strip_breaks_keeps_line_breaks(self) -> None:
        self.assertEqual(strip_breaks("first line\nsecond line"), "first line\nsecond line")

    def test_strip_breaks_adds_no_line_breaks_at_an_emoji(self) -> None:
        for body in ("yellow dustballs 💀could swear nyx had that tint", "ask in #💬general"):
            with self.subTest(body=body):
                self.assertEqual(strip_breaks(body), body)


class SendPacedTest(unittest.IsolatedAsyncioTestCase):
    """The operator's canned messages (``Reply.canned``) go out as they were written: a
    blank fallback laid out as a three-line banner arrived as three messages once lines
    started counting as breaks."""

    BANNER = "**==SYSTEM ERROR==** \nCritical system/database error — mind rephrasing? \n**==SYSTEM ERROR==**"

    async def _send(self, text: str, **kwargs) -> list[str]:
        sent: list[str] = []

        async def send_reply(channel, piece, **_):
            sent.append(piece)
            return []

        with patch.object(replies, "send_reply", send_reply), patch.object(
            replies, "_pace", AsyncMock()
        ), patch.object(replies.asyncio, "sleep", AsyncMock()):
            await replies.send_paced(object(), text, **kwargs)
        return sent

    async def test_a_reply_is_split_into_its_beats(self) -> None:
        self.assertEqual(await self._send("cursed 😭\nperfect match"), ["cursed 😭", "perfect match"])

    async def test_canned_text_is_sent_whole(self) -> None:
        self.assertEqual(await self._send(self.BANNER, split=False), [self.BANNER])


class TypingAlreadyShownTest(unittest.IsolatedAsyncioTestCase):
    """A slow answer brings "typing…" up while it's still being written. The reply used to be
    typed out in full again after that, so the slowest answers also waited the longest."""

    class _Channel:
        @contextlib.asynccontextmanager
        async def typing(self):
            yield

    async def _paces(self, text: str, **kwargs) -> list[float]:
        pace = AsyncMock()
        with patch.object(replies, "send_reply", AsyncMock(return_value=[])), \
                patch.object(replies, "_pace", pace), \
                patch.object(replies, "TYPING_JITTER", (1.0, 1.0)), \
                patch.object(replies.asyncio, "sleep", AsyncMock()):
            await replies.send_paced(object(), text, **kwargs)
        return [call.args[1] for call in pace.await_args_list]

    async def test_it_comes_off_the_first_message_only(self) -> None:
        text = "x" * 72 + "\n" + "y" * 72  # 4 s each
        self.assertEqual(await self._paces(text), [4.0, 4.0])
        self.assertEqual(await self._paces(text, typed=1.5), [2.5, 4.0])
        self.assertEqual(await self._paces(text, typed=9.0), [4.0])

    async def test_a_quick_answer_has_shown_nothing(self) -> None:
        async with replies.composing(self._Channel()) as draft:
            await asyncio.sleep(0)
        self.assertEqual(draft.typed, 0.0)

    async def test_a_slow_answer_counts_from_when_the_indicator_came_up(self) -> None:
        with patch.object(replies, "QUIET_THINKING", 0.05):
            async with replies.composing(self._Channel()) as draft:
                await asyncio.sleep(0.25)
        self.assertGreater(draft.typed, 0.1)
        self.assertLess(draft.typed, 0.25)

    async def test_typing_from_before_a_pause_doesnt_count(self) -> None:
        """A PIN prompt takes the indicator down, for as long as someone takes to answer."""
        with patch.object(replies, "QUIET_THINKING", 0.0):
            async with replies.composing(self._Channel()) as draft:
                await asyncio.sleep(0.3)
                with replies.typing_paused():
                    await asyncio.sleep(0.02)
                await asyncio.sleep(0.05)
        self.assertLess(draft.typed, 0.25)


class AnchorForTest(unittest.TestCase):
    def test_quiet_channel_gets_no_reply_reference(self) -> None:
        target = _msg(mid=100)
        self.assertIsNone(anchor_for(_bot(), target))

    def test_dm_never_anchors(self) -> None:
        self.assertIsNone(anchor_for(_bot(), _msg(mid=100, dm=True)))

    def test_room_moved_on_anchors(self) -> None:
        target = _msg(mid=100)
        newer = _msg(mid=101, author_id=7)
        self.assertIs(anchor_for(_bot(cached=[target, newer]), target), target)

    def test_our_own_later_message_does_not_count_as_the_room_moving_on(self) -> None:
        target = _msg(mid=100)
        ours = _msg(mid=101, author_id=99)
        self.assertIsNone(anchor_for(_bot(cached=[target, ours]), target))

    def test_other_channels_do_not_count(self) -> None:
        target = _msg(mid=100, channel_id=10)
        elsewhere = _msg(mid=101, channel_id=11, author_id=7)
        self.assertIsNone(anchor_for(_bot(cached=[elsewhere]), target))

    def test_scrolled_away_message_anchors(self) -> None:
        target = _msg(mid=100, age=STALE_ANCHOR + 5)
        self.assertIs(anchor_for(_bot(), target), target)

    def test_no_message_at_all(self) -> None:
        self.assertIsNone(anchor_for(_bot(), None))


class TypingPaceTest(unittest.TestCase):
    def test_short_and_long_replies_stay_in_bounds(self) -> None:
        for text in ("np", "x" * 4000, ""):
            secs = typing_seconds(text)
            self.assertGreater(secs, 0)
            self.assertLessEqual(secs, TYPING_MAX * 1.2)
            self.assertGreaterEqual(secs, TYPING_MIN * 0.85)

    def test_longer_text_takes_longer_to_type(self) -> None:
        """Jitter must not swamp the signal — that's the whole point of the pacing."""
        self.assertLess(max(typing_seconds("ok") for _ in range(20)),
                        min(typing_seconds("x" * 300) for _ in range(20)))


class ToneNotesRefreshTest(unittest.TestCase):
    """A style rewrite that only reaches new installs isn't a rewrite. The seed list is
    the mechanism, and it has to keep growing — an entry dropped from it is a server that
    quietly keeps a default nobody chose."""

    def test_every_superseded_seed_moves_forward(self) -> None:
        for old in SUPERSEDED_TONE_NOTES:
            self.assertEqual(refreshed_tone_notes(old), DEFAULT_TONE_NOTES)
            self.assertEqual(refreshed_tone_notes(f"  {old}\n"), DEFAULT_TONE_NOTES)

    def test_the_1_4_4_seed_is_still_listed(self) -> None:
        """The release before this one refreshed servers onto its own seed; matching only
        the oldest would strand exactly the ones that refresh reached."""
        self.assertGreaterEqual(len(SUPERSEDED_TONE_NOTES), 2)

    def test_an_admins_own_writing_is_never_touched(self) -> None:
        for text in ("be nice", SUPERSEDED_TONE_NOTES[0] + "\n- and be brief", "formal, always"):
            self.assertIsNone(refreshed_tone_notes(text))

    def test_the_current_default_is_left_alone(self) -> None:
        """Not merely a no-op: returning it would dirty the row on every connect."""
        self.assertIsNone(refreshed_tone_notes(DEFAULT_TONE_NOTES))

    def test_empty_notes_stay_empty(self) -> None:
        """Cleared on purpose is a choice too — the persona alone carries the voice."""
        self.assertIsNone(refreshed_tone_notes(""))
        self.assertIsNone(refreshed_tone_notes("   \n "))

    def test_the_current_default_is_not_also_a_superseded_one(self) -> None:
        self.assertNotIn(DEFAULT_TONE_NOTES.strip(), [s.strip() for s in SUPERSEDED_TONE_NOTES])

    def test_the_default_teaches_the_split_marker(self) -> None:
        """The examples are what carry the rhythm; the marker has to survive edits here."""
        self.assertIn(SPLIT_MARKER, DEFAULT_TONE_NOTES)


class ChannelNoteTest(unittest.TestCase):
    def test_names_the_room(self) -> None:
        note = channel_note("help")
        self.assertIn("#help", note)
        self.assertIn("register", note)

    def test_topic_is_quoted_and_clipped(self) -> None:
        note = channel_note("#general", "  chat about   anything  ")
        self.assertIn('"chat about anything"', note)
        self.assertLess(len(channel_note("general", "x" * 5000)), 900)

    def test_no_channel_no_note(self) -> None:
        self.assertEqual(channel_note(""), "")
        self.assertEqual(channel_note("  "), "")


if __name__ == "__main__":
    unittest.main()
