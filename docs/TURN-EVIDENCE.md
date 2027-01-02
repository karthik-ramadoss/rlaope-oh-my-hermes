# Turn Evidence and Cron Policy

This page is for operators. It describes the checks OMH runs on a reply and on
cron changes, and how to switch them off.

## Claim guard

OMH keeps metadata-only receipts for each session and turn. It compares the
reply with them.

- A reply that says a tool is unavailable, while the tool is bound and no call
  to it was blocked or failed, gets an `[OMH false-denial notice]`.
- A reply that claims tested, fixed, pushed, verified or an opened pull request
  without a matching receipt from the same turn gets an `[OMH receipt notice]`. A
  fix needs an edit and a successful check. A push needs an observed remote ref
  update.
- Only the same turn counts. A true sentence about an earlier turn ("Yes, I pushed
  the branch.") gets the notice too, and the reply itself is not changed.

Words that admit a gap claim nothing, and neither does what they are about:
"unverified", "I could not verify that the tests passed", "not all tests passed".
The rest of the sentence still counts, so "All tests passed; unverified on
Windows" gets the notice without a test receipt. A plain "Done." claims nothing.

A turn that edited files can be asked to continue before it ends. A turn with no
file edit cannot be retried on stock Hermes, so it only gets the notice.

`OMH_CLAIM_GUARD` selects the mode: `on` (default), `shadow` or `off`.

The guard matches English and Portuguese phrasings. It can miss a claim or flag
an honest one.

## What counts as a test run

The exit code counts when it is the test command's own: the command alone, or in
a chain of `&&`. A `;`, a new line or a pipe such as `| tail` can hide it. There
the command earns a receipt only when OMH knows every part of it and the test
runner's own summary shows the pass.

A run earns no receipt when:

- it only skipped or collected tests, or ran none;
- it was started in the background, which shows that it began and not how it ended;
- it is an `npm test` that shows no test count;
- its output went to a file and nothing was left to read, as in `pytest > log.txt`.
  Lint and type checks are the exception, because their exit code is enough;
- it is a project script such as `verify.sh` whose output reports a failure.

Hermes drops the middle of an output over 50,000 characters, and OMH reads at most
the last 64,000. A failure it can see always wins over a pass. One in the missing
part is not seen, so a shortened output earns a receipt only when the exit code is
the test command's own, and a project script earns none. In a `&&` chain with other
steps, the test runner's pass must also be visible.

Tests that earned no receipt do not take one from a `git push` after them.

## Refusal records

An OMH refusal carries one `omh_denial/v1` record that names the gate that
refused.

## Cron policy gate

The gate reads `cronjob_manage` create, update and resume calls. It refuses a
call when any of these is true:

- the person did not ask for it, without conditions, in an attended turn;
- the job has no repeat cap, or has more than 20 agent runs or 200 script runs
  left;
- the job runs more often than every 30 minutes (agent) or 10 minutes (script).

A run count the person types (`150 runs`, `repeat 150`) allows a total up to
that number, above the 20 or 200 run cap. In a gateway reply to a cron
delivery, a message that is only a count, such as `110 runs at least`, also
counts as the request: it changes that job's `repeat` and nothing else. The
quoted report picks the job and never grants anything.

Exceptions go in `<omh_home>/cron-allowlist.json`:

```json
{"jobs": [{"name": "storage guard", "reason": "disk safety net"}]}
```

An entry names a job by `id` or `name`. When both are present the ID binds
the exception, even after a rename. It can set `max_repeat`,
`min_interval_minutes` and `allow_unbounded`. A malformed file allows nothing.

The gate does not see jobs created through the Hermes CLI or API, and it does
not stop jobs that are already scheduled. `omh cron audit` reports the current
state and changes nothing.

With `main_session: free`, set `open_goals_cron: on` in
`plugins.entries.omh.settings` and open a personal chat to register the
`omh-goals` job. When the setting is absent, a name-based exception that
allows unbounded runs at 30-minute intervals can also opt in. Setting it
to `off` prevents registration and preserves an existing job.

Open goals and Outcomes need the active local `omh-goals` script job. A
leftover script or paused job cannot move a card. Resume a paused job in
Hermes before asking for the goal again. The opt-in covers that managed
half-hour script in `omh cron audit`. An unrelated job with the same title
still needs its own exception.
