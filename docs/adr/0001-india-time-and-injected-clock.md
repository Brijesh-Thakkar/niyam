# 0001: India time and an injected clock

**Status:** accepted, 23 December 2026. **Requirements:** COR-23, PRD 16, Appendix C.

## Context

A rule dated 1 April 2027 applies from 00:00 in India, which is 18:30 UTC on 31 March. Our servers run in UTC, so asking the machine for today's date gives the wrong answer for five and a half hours every day.

COR-23 says status is worked out from dates when a question is asked. The April 2027 switch must happen with no deployment, and we must be able to test it before then.

## Decision

- Instants are timezone-aware and in UTC. Legal dates are plain `date` values that mean a day in India.
- Code that needs the time takes a `Clock`. Production passes `SystemClock`, and tests pass `FixedClock`, which rejects naive datetimes.
- Only `today_ist` and `ist_day_start_utc` convert between the two. Both use the `Asia/Kolkata` zone.
- Ruff bans direct calls to `datetime.now()`, `date.today()` and their variants. One line inside `SystemClock` is exempt.
- `tzdata` is a runtime dependency, because slim containers may have no timezone files.

## Alternatives rejected

- **Set the server's timezone to India.** The answer would depend on a hidden host setting, and a new host could silently change it.
- **Store India-time datetimes.** Logs, databases and APIs work in UTC, and mixing the two invites mistakes.
- **Add a fixed 5:30 offset.** It works today, but the named zone says what we mean and follows any future change in law.
- **Patch the time in tests (such as freezegun).** It adds a dependency and hides which code depends on the time.
- **Rely on code review instead of a lint rule.** One missed call would bring the bug back.

## Consequences

- The switch at midnight can be tested to the microsecond, today.
- Functions that need the time have one more argument.
- The lint rule doesn't catch every route to the machine's clock, such as `time.time()`. Review still matters.
- If the timezone rules change, we must update `tzdata`.
