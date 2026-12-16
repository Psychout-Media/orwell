#!/usr/bin/env python3
"""The CI shard tables (ci/test-durations.json, ci/bdd-durations.json) are balancing hints that go stale as tests change: one 350 s feature that the BDD table did not know made one leg run 11 minutes
beside legs of 5, and every run waited on it. `ci/durations-stamp.json` records when both were last refreshed (the refresh scripts write it). This prints a GitHub warning (never a failure: a stale
table only makes a leg slower) when the stamp is older than MAX_AGE_DAYS, naming the refresh commands."""
import datetime
import json
import os
import sys

MAX_AGE_DAYS = 7
HERE = os.path.dirname(os.path.abspath(__file__))


def age_days(today=None):
    try:
        stamp = json.load(open(os.path.join(HERE, "durations-stamp.json"), encoding="utf-8"))["refreshedAt"]
        then = datetime.date.fromisoformat(stamp)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return ((today or datetime.date.today()) - then).days


def main(today=None):
    age = age_days(today)
    if age is None:
        print("::warning::ci/durations-stamp.json is missing or unreadable: refresh the shard tables (node ci/refresh-test-durations.mjs, node ci/refresh-bdd-durations.mjs; docs/CI.md)")
    elif age > MAX_AGE_DAYS:
        print(f"::warning::the CI shard tables are {age} days old (limit {MAX_AGE_DAYS}): refresh them from two or three green main runs (node ci/refresh-test-durations.mjs, node ci/refresh-bdd-durations.mjs; docs/CI.md)")
    else:
        print(f"shard tables refreshed {age} day(s) ago: fine")
    return 0


if __name__ == "__main__":
    sys.exit(main())
