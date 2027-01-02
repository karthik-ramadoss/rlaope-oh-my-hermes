# Turn Evidence and Cron Policy

This page is for operators. It describes the checks OMH runs on a reply and on
cron changes, and how to switch them off.

## Claim guard

OMH keeps metadata-only receipts for each session and turn. It compares the
reply with them.

- A reply that says a tool is unavailable, while the tool is bound and no call
  to it was blocked or failed, gets an `[OMH false-denial notice]`.
- A reply that claims tested, fixed, pushed, verified or an opened pull request
  without a matching receipt gets an `[OMH receipt notice]`. A fix needs an edit
  and a successful check. A push needs an observed remote ref update.

A reply may speak of an earlier turn of the session: "Yes, I pushed the branch."
The newest earlier turn that tried the same thing decides. A push that was
refused or a test run that failed does not back the claim, and a file edit after
a test run makes that pass out of date. This turn answers for itself when it
edited a file or tried the same thing, so a turn that edits a file and then
mentions an earlier push still gets the notice.

OMH keeps receipts in memory for the last 256 turns. In a session that was
resumed or compacted, or whose older turns were dropped, it cannot tell that
earlier work was not done, so it does not flag such a claim.

Words that admit a gap claim nothing: "unverified", "I could not verify it",
"not all tests passed". A plain "Done." claims nothing either.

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

A run earns no receipt when it only skipped or collected tests, or ran none. An
`npm test` that shows no test count earns none. Output sent to a file leaves
nothing to read, so `python -m unittest > log.txt` earns none.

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
