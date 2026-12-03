# NIGHT SIGNAL incident diagnostics

Use these sidecars after a missed, provisional or failed issue. They record observations;
they are not a second publication gate and are never fed into model prompts or Pages.

1. Find `night-signal-source-diagnostics-<issue>-<run>-<attempt>` on the collection run.
   It records per-original-URL (SHA-256, exact URL) direct/reader attempts and outcomes,
   search and recovery observations, and whether a source yielded a usable body. A 403 is
   an observed HTTP response, not proof of a paywall. Multiple observations per source
   can coexist. A source absence is unknown, not evidence of success. This is detail for
   discovery enrichment, not a replacement for registered-source checks or early run logs.
2. Find `independent-editor-diagnostics-<run>-<attempt>` on the matching editor run.
   `event_source_diagnostics.json` identifies request, event, evidence and source fingerprints;
   `event_failure_diagnostics.json` (if present) contains compact failure classes and known checks
   without free-text model output; `model_usage.json` reports run-level input/output costs,
   measured versus estimated calls and resource stops. Missing records do not certify success.
3. Run `python3 scripts/night_signal_diagnostics.py source_diagnostics.json event_source_diagnostics.json`
   on the downloaded files. It refuses different issues or Evidence hashes. An empty source
   match means not recorded (e.g., a registered primary source with no enrichment step).
   Never assume a related recovery result is the original article. Join editor failures only
   from the same run and attempt. If collection or editor stopped before writing its sidecar,
   use Actions logs and mark the unavailable detail unknown.
4. Compare with the existing publication runtime checkpoint, Pages service receipt and
   reader verification. A source issue, editorial rejection, model budget stop and
   publication failure are different stages; they can affect the same issue independently.

Retained for 14 days as compact Actions artifacts. The diagnostics don't add collection
requests or inference calls, alter retry limits or lower quality requirements. Artifacts in a
public repository can be downloadable: no request URL, article excerpts, exception text,
credentials or model draft is written to the new compact sidecars.
