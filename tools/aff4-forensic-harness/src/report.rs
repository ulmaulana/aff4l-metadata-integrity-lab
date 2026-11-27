//! The JSON contract of the harness: one object on stdout per invocation.
//!
//! ```json
//! {"harness_version": "0.1.0", "library": "aff4-forensic", "library_version": "0.1.2",
//!  "verdict": "valid" | "invalid" | "error",
//!  "checks": [{"name": "...", "outcome": "...", "detail": "..."}],
//!  "error": null | "..."}
//! ```
//!
//! The verdict is taken from what `aff4_forensic::audit_image` returned and
//! nothing else. Its documented contract (aff4-forensic 0.1.2, `src/lib.rs`
//! lines 87-94) is: an empty finding list means every declared hash reconciled
//! and no region was unreadable; an `Err` means the image could not be opened
//! or parsed. So `Ok([])` is "valid", `Ok([..])` with at least one finding is
//! "invalid" and `Err(_)` is "error". The harness never adds checks of its own.

use serde_json::{json, Value};

/// Version of this harness (from `Cargo.toml`).
pub const HARNESS_VERSION: &str = env!("CARGO_PKG_VERSION");
/// Name of the wrapped library.
pub const LIBRARY: &str = "aff4-forensic";
/// Version of the wrapped library; must equal the `=` pin in `Cargo.toml`.
pub const LIBRARY_VERSION: &str = "0.1.2";

/// Exit code when the library ran to completion (verdict valid or invalid).
pub const EXIT_RAN: u8 = 0;
/// Exit code for a usage error or an unreadable input path.
pub const EXIT_USAGE_OR_IO: u8 = 2;
/// Exit code when the library returned an error (or panicked).
pub const EXIT_LIBRARY_ERROR: u8 = 3;

/// Name of the check entry that describes the `audit_image` call itself.
pub const AUDIT_CHECK: &str = "audit_image";

/// The verdict field.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Verdict {
    Valid,
    Invalid,
    Error,
}

impl Verdict {
    pub fn as_str(self) -> &'static str {
        match self {
            Verdict::Valid => "valid",
            Verdict::Invalid => "invalid",
            Verdict::Error => "error",
        }
    }
}

/// One entry of the `checks` array.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Check {
    pub name: String,
    pub outcome: String,
    pub detail: String,
}

/// The parts of an `aff4_forensic::Finding` the report uses, copied out
/// verbatim so the mapping can be tested without the library's types.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FindingView {
    /// `Finding::code`, e.g. `AFF4-HASH-MISMATCH`.
    pub code: String,
    /// `Finding::severity` rendered with its `Display` impl, e.g. `HIGH`.
    pub severity: Option<String>,
    /// `Finding::note`.
    pub note: String,
}

/// A complete harness result: what is printed and the process exit code.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Report {
    pub verdict: Verdict,
    pub checks: Vec<Check>,
    pub error: Option<String>,
    pub exit_code: u8,
}

impl Report {
    /// `audit_image` returned `Ok(findings)`.
    pub fn from_findings(findings: &[FindingView]) -> Self {
        let verdict = if findings.is_empty() {
            Verdict::Valid
        } else {
            Verdict::Invalid
        };
        let mut checks = Vec::with_capacity(findings.len() + 1);
        checks.push(Check {
            name: AUDIT_CHECK.to_string(),
            outcome: "completed".to_string(),
            detail: format!(
                "aff4_forensic::audit_image returned {} finding(s)",
                findings.len()
            ),
        });
        checks.extend(findings.iter().map(|finding| Check {
            name: finding.code.clone(),
            outcome: "finding".to_string(),
            detail: match &finding.severity {
                Some(severity) => format!("severity {severity}: {}", finding.note),
                None => format!("unrated: {}", finding.note),
            },
        }));
        Report {
            verdict,
            checks,
            error: None,
            exit_code: EXIT_RAN,
        }
    }

    /// `audit_image` returned `Err(error)`; `message` is the error's `Display`.
    pub fn from_library_error(message: &str) -> Self {
        Report {
            verdict: Verdict::Error,
            checks: vec![Check {
                name: AUDIT_CHECK.to_string(),
                outcome: "error".to_string(),
                detail: message.to_string(),
            }],
            error: Some(message.to_string()),
            exit_code: EXIT_LIBRARY_ERROR,
        }
    }

    /// `audit_image` panicked; `message` is the panic payload if it was a string.
    pub fn from_library_panic(message: &str) -> Self {
        let text = format!("aff4_forensic::audit_image panicked: {message}");
        Report {
            verdict: Verdict::Error,
            checks: vec![Check {
                name: AUDIT_CHECK.to_string(),
                outcome: "panic".to_string(),
                detail: text.clone(),
            }],
            error: Some(text),
            exit_code: EXIT_LIBRARY_ERROR,
        }
    }

    /// Wrong arguments or an input path that cannot be read; the library was not called.
    pub fn usage_or_io_error(message: &str) -> Self {
        Report {
            verdict: Verdict::Error,
            checks: Vec::new(),
            error: Some(message.to_string()),
            exit_code: EXIT_USAGE_OR_IO,
        }
    }

    pub fn to_json(&self) -> Value {
        let checks: Vec<Value> = self
            .checks
            .iter()
            .map(|check| {
                json!({
                    "name": check.name,
                    "outcome": check.outcome,
                    "detail": check.detail,
                })
            })
            .collect();
        json!({
            "harness_version": HARNESS_VERSION,
            "library": LIBRARY,
            "library_version": LIBRARY_VERSION,
            "verdict": self.verdict.as_str(),
            "checks": checks,
            "error": self.error,
        })
    }

    /// The single line printed on stdout.
    pub fn to_json_line(&self) -> String {
        self.to_json().to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mismatch() -> FindingView {
        FindingView {
            code: "AFF4-HASH-MISMATCH".to_string(),
            severity: Some("HIGH".to_string()),
            note: "stored SHA256 aff4:hash (aa) does not match".to_string(),
        }
    }

    fn keys(value: &Value) -> Vec<String> {
        let mut keys: Vec<String> = value
            .as_object()
            .expect("an object")
            .keys()
            .cloned()
            .collect();
        keys.sort();
        keys
    }

    #[test]
    fn library_version_matches_the_cargo_pin() {
        let manifest = include_str!("../Cargo.toml");
        assert!(manifest.contains(&format!("aff4-forensic = \"={LIBRARY_VERSION}\"")));
    }

    #[test]
    fn no_findings_is_valid_with_exit_zero() {
        let report = Report::from_findings(&[]);
        assert_eq!(report.verdict, Verdict::Valid);
        assert_eq!(report.exit_code, EXIT_RAN);
        let value = report.to_json();
        assert_eq!(value["verdict"], "valid");
        assert!(value["error"].is_null());
        let checks = value["checks"].as_array().expect("checks array");
        assert_eq!(checks.len(), 1);
        assert_eq!(checks[0]["name"], AUDIT_CHECK);
        assert_eq!(checks[0]["outcome"], "completed");
        assert_eq!(
            checks[0]["detail"],
            "aff4_forensic::audit_image returned 0 finding(s)"
        );
    }

    #[test]
    fn any_finding_is_invalid_and_listed_verbatim() {
        let unrated = FindingView {
            code: "AFF4-HASH-UNREADABLE".to_string(),
            severity: None,
            note: "512 bytes at virtual offset 100".to_string(),
        };
        let report = Report::from_findings(&[mismatch(), unrated]);
        assert_eq!(report.verdict, Verdict::Invalid);
        assert_eq!(report.exit_code, EXIT_RAN);
        let value = report.to_json();
        assert_eq!(value["verdict"], "invalid");
        assert!(value["error"].is_null());
        let checks = value["checks"].as_array().expect("checks array");
        assert_eq!(checks.len(), 3);
        assert_eq!(
            checks[0]["detail"],
            "aff4_forensic::audit_image returned 2 finding(s)"
        );
        assert_eq!(checks[1]["name"], "AFF4-HASH-MISMATCH");
        assert_eq!(checks[1]["outcome"], "finding");
        assert_eq!(
            checks[1]["detail"],
            "severity HIGH: stored SHA256 aff4:hash (aa) does not match"
        );
        assert_eq!(checks[2]["name"], "AFF4-HASH-UNREADABLE");
        assert_eq!(
            checks[2]["detail"],
            "unrated: 512 bytes at virtual offset 100"
        );
    }

    #[test]
    fn library_error_is_error_with_exit_three() {
        let report = Report::from_library_error("not a valid AFF4 image: x");
        assert_eq!(report.exit_code, EXIT_LIBRARY_ERROR);
        let value = report.to_json();
        assert_eq!(value["verdict"], "error");
        assert_eq!(value["error"], "not a valid AFF4 image: x");
        assert_eq!(value["checks"][0]["name"], AUDIT_CHECK);
        assert_eq!(value["checks"][0]["outcome"], "error");
        assert_eq!(value["checks"][0]["detail"], "not a valid AFF4 image: x");
    }

    #[test]
    fn library_panic_is_error_with_exit_three() {
        let report = Report::from_library_panic("boom");
        assert_eq!(report.exit_code, EXIT_LIBRARY_ERROR);
        let value = report.to_json();
        assert_eq!(value["verdict"], "error");
        assert_eq!(value["error"], "aff4_forensic::audit_image panicked: boom");
        assert_eq!(value["checks"][0]["outcome"], "panic");
    }

    #[test]
    fn usage_error_has_no_checks_and_exit_two() {
        let report = Report::usage_or_io_error("usage: aff4-forensic-harness <container-path>");
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
        let value = report.to_json();
        assert_eq!(value["verdict"], "error");
        assert_eq!(
            value["error"],
            "usage: aff4-forensic-harness <container-path>"
        );
        assert_eq!(value["checks"].as_array().expect("checks array").len(), 0);
    }

    #[test]
    fn json_has_exactly_the_contract_keys_and_types() {
        for report in [
            Report::from_findings(&[]),
            Report::from_findings(&[mismatch()]),
            Report::from_library_error("e"),
            Report::usage_or_io_error("u"),
        ] {
            let value = report.to_json();
            assert_eq!(
                keys(&value),
                [
                    "checks",
                    "error",
                    "harness_version",
                    "library",
                    "library_version",
                    "verdict"
                ]
            );
            assert_eq!(value["harness_version"], HARNESS_VERSION);
            assert_eq!(value["library"], "aff4-forensic");
            assert_eq!(value["library_version"], "0.1.2");
            assert!(["valid", "invalid", "error"]
                .contains(&value["verdict"].as_str().expect("verdict string")));
            assert!(value["error"].is_null() || value["error"].is_string());
            for check in value["checks"].as_array().expect("checks array") {
                assert_eq!(keys(check), ["detail", "name", "outcome"]);
                assert!(check["name"].is_string());
                assert!(check["outcome"].is_string());
                assert!(check["detail"].is_string());
            }
        }
    }

    #[test]
    fn json_line_is_one_line_that_parses_back() {
        let report = Report::from_findings(&[FindingView {
            code: "AFF4-HASH-MISMATCH".to_string(),
            severity: Some("HIGH".to_string()),
            note: "line one\nline two \"quoted\"".to_string(),
        }]);
        let line = report.to_json_line();
        assert!(!line.contains('\n'));
        let parsed: Value = serde_json::from_str(&line).expect("valid JSON");
        assert_eq!(parsed, report.to_json());
    }

    #[test]
    fn verdict_strings_are_stable() {
        assert_eq!(Verdict::Valid.as_str(), "valid");
        assert_eq!(Verdict::Invalid.as_str(), "invalid");
        assert_eq!(Verdict::Error.as_str(), "error");
    }
}
