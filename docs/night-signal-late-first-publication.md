# First publication after the recovery window

The normal recovery cutoff and the historical correction lane serve different
purposes. After 06:00 JST a missing prior issue cannot be inserted by either:
historical corrections require an existing accepted original. Do not create a
fake prior publication, reinterpret a staging receipt as a producer receipt, or
temporarily point the latest-issue marker at the missed date.

`night_signal_late_first_publication.py` now implements **local release
staging** for this case. It requires the exact sealed edition and both approved
digests, no pending editorial IDs, and no known/unknown internal coverage gaps.
It requires the caller's verified observation that the dated URL is absent,
and the verified live root bytes must match the current baseline exactly.
It re-renders and runs the normal edition gates in a clean workspace. The
only output page changes are the dated issue (including all linked details)
and one archive entry. Neither the latest marker nor its index or details are
changed. The staged dated page and link explicitly say it was delayed.
A stage receipt never says it was authorized or visible to readers.

The production installation is not wired in this proposal. Before wiring it:

1. Use a manually authorized trusted producer and authenticated artifact,
   not input metadata asserted by an untrusted branch. Verify the sealed
   source, decisions, build, and stage receipt are bound to the same edition.
2. Recheck the exact remote base, live latest, and dated absence under the
   existing serialized writer lock. Atomically install the dated-only changes
   against the same base. Persist late-edition retention across rolling
   archives, without displacing ordinary current-edition links.
3. Dispatch at most once for the single exact site tree. An ambiguous return
   is a status check, not a reason to send again. Verify latest is byte-for-byte
   unchanged and the dated index, archive and all details match before recording
   delivery. The read-only `--verify-staged <stage-receipt>` command now
   implements that exact reader check. An original on-time miss remains a miss.

The lack of a trusted producer or an unresolved article is not an instruction
to lower those gates. The routine old-issue and on-time publication flows are
unchanged by the staging tool.

## Dated-only delivery workflow (manual, off by default)

The delivery proposal connects the same producer and staging checks to the
existing Pages tree-pinned transport. It runs on trusted main only and takes
an explicit `confirm_publish` input, default false. The writer uses the
same serialized release lock as ordinary publication, rechecks the remote
base and reader baseline, commits only the dated directory, archive index
and retention receipt, and submits one correlated Pages request. It verifies
the bytes of the root, latest and late dated pages and detail files. An
ambiguous dispatch reconciles by request ID, never resubmits. A retention
receipt is not a delivery receipt; ordinary retention keeps its existing cap
and retains exact late editions separately.

On partial failure after commit, do not rerun publication. Reconcile the
existing Pages request and run the read-only receipt verifier; an installed
date is rejected on re-entry. This change has no schedule and does not change
past on-time metrics. It cannot make an unfinished issue eligible.
