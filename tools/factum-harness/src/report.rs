//! The JSON contract of the harness: one object on stdout per invocation, the
//! same six keys as `tools/aff4-forensic-harness`.
//!
//! ```json
//! {"harness_version": "0.1.0", "library": "factum", "library_version": "2.6.0",
//!  "verdict": "valid" | "invalid" | "error",
//!  "checks": [{"name": "...", "outcome": "...", "detail": "..."}],
//!  "error": null | "..."}
//! ```
//!
//! The verdict follows the mapping the lab records for the "Verify Container"
//! window (docs/verifiers/factum-rs-2.6.0.md, manual test protocol step 7,
//! owner decision of 2026-11-27), applied to the report that
//! `Factum::verify_container_file` returned and to nothing else:
//!
//! - an `Err` from the call is "error" (the GUI shows "Verification failed");
//! - a report whose format is "AFF4 before AFF4-L v1.0 (not supported)" or "not
//!   an AFF4 container" is "error" (the window's format line);
//! - otherwise the overall level decides: FAIL is "invalid"; OK and WARN are
//!   "valid", the warnings staying in the checks.
//!
//! The harness never adds a check of its own and never changes a finding.

use serde_json::{Value, json};

/// Version of this harness (from `Cargo.toml`).
pub const HARNESS_VERSION: &str = env!("CARGO_PKG_VERSION");
/// Name of the wrapped library.
pub const LIBRARY: &str = "factum";
/// Version of the wrapped library; must equal `factum::VERSION`.
pub const LIBRARY_VERSION: &str = "2.6.0";

/// Exit code when the library ran to completion (verdict valid or invalid).
pub const EXIT_RAN: u8 = 0;
/// Exit code for a usage error or an unreadable input path.
pub const EXIT_USAGE_OR_IO: u8 = 2;
/// Exit code when the library returned an error, panicked, or reported a
/// container it does not support.
pub const EXIT_LIBRARY_ERROR: u8 = 3;

/// Name of the check entry that describes the verification call itself.
pub const CALL_CHECK: &str = "verify_container_file";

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

/// One `factum::verifier::Finding`, copied out verbatim.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FindingView {
    /// `Level::as_str`: "OK", "WARN" or "FAIL".
    pub level: String,
    /// `Finding::code`, e.g. `turtle_hash`.
    pub code: String,
    /// `Finding::message`.
    pub message: String,
}

/// One `factum::container::verify::StateResult`, copied out verbatim.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StateView {
    pub label: String,
    pub files: usize,
    pub turtle_sha256: String,
}

/// The parts of a `ContainerReport` the output uses.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReportView {
    /// The format line of the Verify Container window.
    pub format: String,
    /// `ContainerReport::overall()` rendered with `Level::as_str`.
    pub overall: String,
    pub checked_files: usize,
    pub discarded_tail: u64,
    pub states: Vec<StateView>,
    pub findings: Vec<FindingView>,
}

/// A complete harness result: what is printed and the process exit code.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Report {
    pub verdict: Verdict,
    pub checks: Vec<Check>,
    pub error: Option<String>,
    pub exit_code: u8,
}

/// The two format lines of the window that mean "factum did not check this".
pub const UNSUPPORTED_FORMATS: [&str; 2] = [
    "AFF4 before AFF4-L v1.0 (not supported)",
    "not an AFF4 container",
];

impl Report {
    /// `verify_container_file` returned `Ok(report)`.
    pub fn from_report(view: &ReportView) -> Self {
        let mut checks = Vec::with_capacity(view.states.len() + view.findings.len() + 1);
        checks.push(Check {
            name: CALL_CHECK.to_string(),
            outcome: "completed".to_string(),
            detail: format!(
                "format: {}; overall: {}; checked files: {}; states: {}; bytes after the last state: {}",
                view.format,
                view.overall,
                view.checked_files,
                view.states.len(),
                view.discarded_tail
            ),
        });
        checks.extend(view.states.iter().map(|state| Check {
            name: "state".to_string(),
            outcome: "recorded".to_string(),
            detail: format!(
                "{}; {} files listed; information.turtle SHA-256 {}",
                state.label, state.files, state.turtle_sha256
            ),
        }));
        checks.extend(view.findings.iter().map(|finding| Check {
            name: finding.code.clone(),
            outcome: finding.level.to_lowercase(),
            detail: finding.message.clone(),
        }));
        if UNSUPPORTED_FORMATS.contains(&view.format.as_str()) {
            let message = format!("factum reports the format \"{}\"", view.format);
            return Report {
                verdict: Verdict::Error,
                checks,
                error: Some(message),
                exit_code: EXIT_LIBRARY_ERROR,
            };
        }
        let verdict = if view.overall == "FAIL" {
            Verdict::Invalid
        } else {
            Verdict::Valid
        };
        Report {
            verdict,
            checks,
            error: None,
            exit_code: EXIT_RAN,
        }
    }

    /// `verify_container_file` returned `Err(error)`; `message` is the error's `Display`.
    pub fn from_library_error(message: &str) -> Self {
        Report {
            verdict: Verdict::Error,
            checks: vec![Check {
                name: CALL_CHECK.to_string(),
                outcome: "error".to_string(),
                detail: message.to_string(),
            }],
            error: Some(message.to_string()),
            exit_code: EXIT_LIBRARY_ERROR,
        }
    }

    /// The call panicked; `message` is the panic payload if it was a string.
    pub fn from_library_panic(message: &str) -> Self {
        let text = format!("factum::containers::Factum::verify_container_file panicked: {message}");
        Report {
            verdict: Verdict::Error,
            checks: vec![Check {
                name: CALL_CHECK.to_string(),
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

    fn view(format: &str, overall: &str, findings: &[(&str, &str, &str)]) -> ReportView {
        ReportView {
            format: format.to_string(),
            overall: overall.to_string(),
            checked_files: 2,
            discarded_tail: 0,
            states: vec![StateView {
                label: "current (open)".to_string(),
                files: 2,
                turtle_sha256: "ab".repeat(32),
            }],
            findings: findings
                .iter()
                .map(|(level, code, message)| FindingView {
                    level: (*level).to_string(),
                    code: (*code).to_string(),
                    message: (*message).to_string(),
                })
                .collect(),
        }
    }

    const OTHER_TOOL: &str = "AFF4-L v1.0, written by another tool";

    #[test]
    fn ok_is_valid() {
        let report = Report::from_report(&view(OTHER_TOOL, "OK", &[]));
        assert_eq!(report.verdict, Verdict::Valid);
        assert_eq!(report.exit_code, EXIT_RAN);
        assert_eq!(report.error, None);
        assert_eq!(report.checks[0].name, CALL_CHECK);
        assert_eq!(report.checks[0].outcome, "completed");
    }

    #[test]
    fn warnings_only_is_valid_and_keeps_the_warnings() {
        let report = Report::from_report(&view(
            OTHER_TOOL,
            "WARN",
            &[("WARN", "not_checked", "gpgsm is not installed")],
        ));
        assert_eq!(report.verdict, Verdict::Valid);
        let last = report.checks.last().unwrap();
        assert_eq!((last.name.as_str(), last.outcome.as_str()), ("not_checked", "warn"));
        assert_eq!(last.detail, "gpgsm is not installed");
    }

    #[test]
    fn a_failure_is_invalid_and_exit_zero() {
        let report = Report::from_report(&view(
            OTHER_TOOL,
            "FAIL",
            &[
                ("WARN", "w", "warning"),
                ("FAIL", "turtle_hash", "information.turtle differs"),
            ],
        ));
        assert_eq!(report.verdict, Verdict::Invalid);
        assert_eq!(report.exit_code, EXIT_RAN);
        let outcomes: Vec<&str> = report.checks.iter().map(|c| c.outcome.as_str()).collect();
        assert_eq!(outcomes, ["completed", "recorded", "warn", "fail"]);
    }

    #[test]
    fn unsupported_formats_are_errors_even_with_a_failure_finding() {
        for format in UNSUPPORTED_FORMATS {
            let report = Report::from_report(&view(format, "FAIL", &[("FAIL", "not_aff4", "x")]));
            assert_eq!(report.verdict, Verdict::Error);
            assert_eq!(report.exit_code, EXIT_LIBRARY_ERROR);
            assert!(report.error.unwrap().contains(format));
            assert_eq!(report.checks.last().unwrap().name, "not_aff4");
        }
    }

    #[test]
    fn library_error_and_panic_are_errors() {
        let error = Report::from_library_error("cannot be read");
        assert_eq!((error.verdict, error.exit_code), (Verdict::Error, EXIT_LIBRARY_ERROR));
        assert_eq!(error.checks[0].outcome, "error");
        let panic = Report::from_library_panic("boom");
        assert_eq!(panic.checks[0].outcome, "panic");
        assert!(panic.error.unwrap().ends_with("boom"));
    }

    #[test]
    fn usage_error_has_no_checks() {
        let report = Report::usage_or_io_error("nope");
        assert_eq!((report.verdict, report.exit_code), (Verdict::Error, EXIT_USAGE_OR_IO));
        assert!(report.checks.is_empty());
    }

    #[test]
    fn json_has_the_six_contract_keys() {
        let value = Report::from_report(&view(OTHER_TOOL, "OK", &[])).to_json();
        let mut keys: Vec<&str> = value.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort_unstable();
        assert_eq!(
            keys,
            ["checks", "error", "harness_version", "library", "library_version", "verdict"]
        );
        assert_eq!(value["library"], "factum");
        assert_eq!(value["library_version"], "2.6.0");
        assert!(!Report::from_report(&view(OTHER_TOOL, "OK", &[])).to_json_line().contains('\n'));
    }
}
