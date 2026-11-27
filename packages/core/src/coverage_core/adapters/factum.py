"""Manual adapter for factum-rs 2.6.0.

factum 2.6.0 verifies a container only in its GUI (Case -> Verify Container...);
its command line has no container verification. The examiner follows the
manual test protocol in docs/verifiers/factum-rs-2.6.0.md and records the
result through the manual-run form.

Verdict rule (owner decision of 2026-11-27): factum's own overall result line
decides. The cross mark (overall FAIL, "<n> failures") is Invalid. No failure
(the check mark, overall OK, "<n> files verified"; or the warning sign only,
overall WARN, "<n> warnings") is Valid, and every warning text goes into the
note. No result window, a "Verification failed" dialog or a crash is Error. The
capability table then decides Not supported.
"""

from coverage_core.adapters.base import ManualAdapter


class FactumAdapter(ManualAdapter):
    key = "factum-rs"
    display_name = "factum-rs"
    version = "2.6.0"
