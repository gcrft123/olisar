"""Splitting a reply that's over Discord's message limit.

Run:  uv run python -m unittest tests.test_chunk_text -v

A line longer than the limit used to be sent ahead of the lines before it, and a code block
cut by the limit was left open in one message and missing its opening fence in the next.
"""

from __future__ import annotations

import random
import re
import unittest

from bot.replies import DISCORD_LIMIT, chunk_text

FENCE = "`" * 3


class ChunkTextTest(unittest.TestCase):
    def test_text_within_the_limit_is_untouched(self) -> None:
        body = f"here:\n{FENCE}py\nx = 1\n{FENCE}"
        self.assertEqual(chunk_text(body), [body])
        self.assertEqual(chunk_text("  \n "), [])

    def test_lines_are_kept_whole(self) -> None:
        self.assertEqual(chunk_text("one two\nthree\nfour", limit=14), ["one two\nthree", "four"])

    def test_an_overlong_line_stays_in_its_place(self) -> None:
        chunks = chunk_text("here's the story:\n" + "A" * 2100 + "\nthe end")
        self.assertEqual(chunks[0], "here's the story:")
        self.assertEqual("".join(chunks[1:]), "A" * 2100 + "\nthe end")

    def test_a_code_block_is_closed_and_reopened_around_a_break(self) -> None:
        code = [f"print('this is line number {n}')" for n in range(120)]
        chunks = chunk_text("\n".join(["here you go", f"{FENCE}py", *code, FENCE, "that's it"]))
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), DISCORD_LIMIT)
            self.assertEqual(chunk.count(FENCE), 2)
        self.assertTrue(chunks[1].startswith(f"{FENCE}py\nprint("))
        sent = [line for chunk in chunks for line in chunk.split("\n") if line.startswith("print")]
        self.assertEqual(sent, code)

    def test_a_block_that_would_open_on_the_last_line_opens_in_the_next_message(self) -> None:
        chunks = chunk_text(f"{'a' * 25}\n{FENCE}py\n{'b' * 20}\n{FENCE}", limit=40)
        self.assertEqual(chunks, ["a" * 25, f"{FENCE}py\n{'b' * 20}\n{FENCE}"])

    def test_a_block_that_opens_on_the_last_line_stays_with_what_leads_up_to_it(self) -> None:
        chunks = chunk_text(f"{'a' * 30}\n{'b' * 20}\n{FENCE}python", limit=40)
        self.assertEqual(chunks, ["a" * 30, f"{'b' * 20}\n{FENCE}python\n{FENCE}"])

    def test_a_closing_fence_never_starts_a_message(self) -> None:
        chunks = chunk_text(f"{FENCE}\n{'a' * 32}\n{FENCE}\n{'b' * 20}", limit=40)
        self.assertEqual(chunks, [f"{FENCE}\n{'a' * 32}\n{FENCE}", "b" * 20])

    def test_no_message_is_blank(self) -> None:
        """Discord refuses a blank message, which would lose the rest of the reply."""
        chunks = chunk_text("A" * 1999 + "\n \n" + "B" * 1999)
        self.assertEqual([c.strip() for c in chunks], ["A" * 1999, "B" * 1999])

    def test_nothing_is_lost_whatever_the_text(self) -> None:
        rng = random.Random(7)
        parts = ["a", "word ", "x" * 30, "y" * 90, "\n", "\n\n", " ", f"\n{FENCE}py\n", f"\n{FENCE}\n"]
        for _ in range(3000):
            text = "".join(rng.choices(parts, k=rng.randint(1, 25)))
            chunks = chunk_text(text, limit=40)
            with self.subTest(text=text):
                if len(chunks) > 1:
                    for chunk in chunks:
                        self.assertLessEqual(len(chunk), 40)
                        self.assertTrue(chunk.strip())
                        self.assertEqual(chunk.count(FENCE) % 2, 0)
                bare = [re.sub(rf"{FENCE}(py\b)?|\s", "", t) for t in (text, "".join(f"{c}\n" for c in chunks))]
                self.assertEqual(*bare)


if __name__ == "__main__":
    unittest.main()
