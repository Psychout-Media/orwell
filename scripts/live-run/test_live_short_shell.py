"""The guard-shell check (T2-real-scene): a shell IS the reply; a long scene that merely says the feed glitched is the narrator's own line. Roles only, no real reply text."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

LEGACY = "Production's feed glitched for a second there \u2014 we lost what just came through. Say that again?"
SCENE = ("GUHost \u2014 Welcome back. " + "The room settles and the houseguests trade looks across the table. " * 25)


def test_the_legacy_shell_fails_alone_and_inside_a_long_reply():
    assert ls.SHELL_RE.search(LEGACY)
    assert ls.SHELL_RE.search(SCENE + LEGACY)  # a shell stitched onto narration still fails
    assert ls.SHELL_RE.search(SCENE + " Responding")


def test_a_short_reply_that_is_only_the_glitch_line_fails():
    assert ls.SHELL_RE.search("The feed glitched, hang on.")


def test_a_long_real_reply_that_says_the_feed_glitched_in_character_passes():
    long_reply = SCENE + " Somebody says the feed glitched on the cards again. " + SCENE
    assert len(long_reply) > 1500 and ls.SHELL_RE.search(long_reply) is None


def test_plain_scene_and_none_are_clean():
    assert ls.SHELL_RE.search(SCENE) is None and ls.SHELL_RE.search("") is None and ls.SHELL_RE.search(None) is None
