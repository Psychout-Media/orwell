"""ORW-1717: a live nightly run that never reached the narrator is not a pass. The harness legs drive a real game against a real model; when the game build refuses every narrator call
(`[text-routing] refused ...`, no keyed direct DeepSeek endpoint), no prose is ever written and the legs' own checks (windows agreeing on an empty transcript) still pass. This reads the front-end's own
log, counts the refused text calls and the narrator rounds that ran, and says so. Counts only: nothing read here is a key, an endpoint row or message text."""
import json
import os
import re

REFUSED = "[text-routing] refused"
ROUND = re.compile(r"\[agent-debug\] round=")
MAX_REFUSED_SHARE = 0.05  # of narrator rounds started plus refusals; with no round count in the log, ANY refusal fails
EXIT_INVALID = 3


def count(log_path: str) -> tuple[int, int]:
    """(refused text calls, narrator rounds started) in a front-end log; (0, 0) when the log is absent."""
    refused = rounds = 0
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if REFUSED in line:
                    refused += 1
                elif ROUND.search(line):
                    rounds += 1
    except OSError:
        pass
    return refused, rounds


def verdict(refused: int, rounds: int) -> tuple[bool, str]:
    """(ok, why). A run is invalid when refusals are more than a small share of the calls it made, or when it refused anything and no round ran."""
    if refused <= 0:
        return True, f"0 refused text calls, {rounds} narrator rounds"
    share = refused / (refused + rounds)
    if rounds == 0:
        return False, f"{refused} narrator calls refused and 0 prose rounds ran: the game build has no keyed direct DeepSeek endpoint here"
    if share > MAX_REFUSED_SHARE:
        return False, f"{refused} of {refused + rounds} narrator calls refused ({share:.0%}, over {MAX_REFUSED_SHARE:.0%})"
    return True, f"{refused} refused of {refused + rounds} narrator calls ({share:.0%})"


def finish(rc: int, out_dir: str, log_name: str = "fe.log") -> int:
    """The leg's exit code, made honest: a run whose narrator calls were refused exits EXIT_INVALID whatever its own checks said. Writes `honesty.json` (counts and the reason) beside the evidence."""
    refused, rounds = count(os.path.join(out_dir, log_name))
    ok, why = verdict(refused, rounds)
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "honesty.json"), "w", encoding="utf-8") as fh:
            json.dump({"ok": ok, "refused": refused, "rounds": rounds, "why": why}, fh, indent=1)
    except OSError:
        pass
    print(f"LIVE-RUN {'HONEST' if ok else 'INVALID'}: {why}", flush=True)
    return rc if ok else EXIT_INVALID
