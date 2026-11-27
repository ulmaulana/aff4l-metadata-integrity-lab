"""Manual adapter for Gemino 2.11.0.

Gemino is a graphical tool for macOS and Windows (Tools -> Verify AFF4-L
Container). The examiner follows the manual test protocol in
docs/verifiers/gemino-2.11.0.md and records the result through the manual-run
form.

Verdict rule: the status Gemino shows decides. "Done" is Valid, "Hash
Verification Error" is Invalid, and an "Unable to Verify" box, a crash or a
verification that never finishes is Error. The verification log goes into the
note. The capability table then decides Not supported.
"""

from coverage_core.adapters.base import ManualAdapter


class GeminoAdapter(ManualAdapter):
    key = "gemino"
    display_name = "Gemino"
    version = "2.11.0"
