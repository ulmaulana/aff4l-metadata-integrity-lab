//! factum-harness: runs `factum::Factum::verify_container_file` (factum 2.6.0),
//! the routine behind "Case -> Verify Container..." in the GUI, on one container
//! and prints exactly one JSON object on stdout.
//!
//! Usage: `factum-harness <container-path>`
//!
//! Exit codes: 0 the library ran (verdict valid or invalid), 2 usage error or
//! unreadable input path, 3 the library returned an error, panicked or
//! reported a container it does not support.
//!
//! The call is the one the GUI worker makes (`src/gui/workers.rs`,
//! `verify_container`, in the 2.6.0 source): a `Db` opened at a path, a
//! `GnupgSigner::without_key`, `Factum::new(&db, &signer)`, a `Gpgsm::new`, and
//! `verify_container_file(path, &gpgsm, &progress, &cancel)`. The GUI opens the
//! examiner's own case database; the harness opens an empty one in a fresh
//! temporary directory, so the case-log comparison inside the call finds no
//! container to compare with, as for any container that did not come from that
//! database. The harness adds no checks, skips none and never turns an error
//! into a verdict: see `report.rs` for the exact mapping.

use std::ffi::OsString;
use std::fs::File;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::Path;
use std::process::ExitCode;
use std::sync::atomic::AtomicBool;

use factum::Factum;
use factum::container::verify::{ContainerFormat, ContainerReport};
use factum::container::x509::Gpgsm;
use factum::db::Db;
use factum::signer::GnupgSigner;

mod report;

use report::{EXIT_USAGE_OR_IO, FindingView, Report, ReportView, StateView};

const USAGE: &str = "usage: factum-harness <container-path>";

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let report = run(&args);
    if report.exit_code == EXIT_USAGE_OR_IO {
        eprintln!("{USAGE}");
    }
    println!("{}", report.to_json_line());
    ExitCode::from(report.exit_code)
}

/// Run the harness on the command-line arguments (program name excluded).
fn run(args: &[OsString]) -> Report {
    let [path] = args else {
        return Report::usage_or_io_error(&format!(
            "expected exactly one argument, got {}; {USAGE}",
            args.len()
        ));
    };
    let path = Path::new(path);
    if let Err(message) = check_readable(path) {
        return Report::usage_or_io_error(&message);
    }
    if factum::VERSION != report::LIBRARY_VERSION {
        return Report::usage_or_io_error(&format!(
            "linked factum is {}, this harness measures {}",
            factum::VERSION,
            report::LIBRARY_VERSION
        ));
    }
    verify(path)
}

/// Reject a path the library could not even open, so that an I/O problem of
/// the run itself is not reported as a verdict of the library.
fn check_readable(path: &Path) -> Result<(), String> {
    let metadata =
        std::fs::metadata(path).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
    if !metadata.is_file() {
        return Err(format!("{} is not a regular file", path.display()));
    }
    File::open(path).map_err(|e| format!("cannot open {}: {e}", path.display()))?;
    Ok(())
}

/// Call the library as the GUI worker does and map its result, unchanged, to a report.
fn verify(path: &Path) -> Report {
    let scratch = match tempfile_dir() {
        Ok(dir) => dir,
        Err(message) => return Report::usage_or_io_error(&message),
    };
    let outcome = catch_unwind(AssertUnwindSafe(|| call_library(&scratch.join("factum.db"), path)));
    let _ = std::fs::remove_dir_all(&scratch);
    match outcome {
        Ok(Ok(report)) => Report::from_report(&view(&report)),
        Ok(Err(message)) => Report::from_library_error(&message),
        Err(payload) => Report::from_library_panic(&panic_message(payload.as_ref())),
    }
}

/// `Factum::verify_container_file` exactly as `gui/workers.rs::verify_container` calls it.
fn call_library(db_path: &Path, path: &Path) -> Result<ContainerReport, String> {
    let db = Db::open(db_path).map_err(|e| e.to_string())?;
    let signer = GnupgSigner::without_key(None);
    let factum = Factum::new(&db, &signer);
    let gpgsm = Gpgsm::new(None);
    let cancel = AtomicBool::new(false);
    factum
        .verify_container_file(path, &gpgsm, &|_, _| {}, &cancel)
        .map_err(|e| e.to_string())
}

fn tempfile_dir() -> Result<std::path::PathBuf, String> {
    let dir = std::env::temp_dir().join(format!("factum-harness-{}", std::process::id()));
    std::fs::create_dir_all(&dir)
        .map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    Ok(dir)
}

/// The format line of the Verify Container window (`src/gui/containers.rs`).
fn format_line(format: ContainerFormat) -> &'static str {
    match format {
        ContainerFormat::Factum => "AFF4-L v1.0, written by factum",
        ContainerFormat::Aff4l => "AFF4-L v1.0, written by another tool",
        ContainerFormat::Legacy => "AFF4 before AFF4-L v1.0 (not supported)",
        ContainerFormat::NotAff4 => "not an AFF4 container",
    }
}

fn view(report: &ContainerReport) -> ReportView {
    ReportView {
        format: format_line(report.format).to_string(),
        overall: report.overall().as_str().to_string(),
        checked_files: report.checked_files,
        discarded_tail: report.discarded_tail,
        states: report
            .states
            .iter()
            .map(|state| StateView {
                label: state.label.clone(),
                files: state.files,
                turtle_sha256: state.turtle_sha256.clone(),
            })
            .collect(),
        findings: report
            .findings
            .iter()
            .map(|finding| FindingView {
                level: finding.level.as_str().to_string(),
                code: finding.code.to_string(),
                message: finding.message.clone(),
            })
            .collect(),
    }
}

fn panic_message(payload: &(dyn std::any::Any + Send)) -> String {
    if let Some(text) = payload.downcast_ref::<&str>() {
        (*text).to_string()
    } else if let Some(text) = payload.downcast_ref::<String>() {
        text.clone()
    } else {
        "non-string panic payload".to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use report::{EXIT_LIBRARY_ERROR, Verdict};

    fn arg(text: &str) -> OsString {
        OsString::from(text)
    }

    #[test]
    fn wrong_argument_count_is_a_usage_error() {
        for args in [vec![], vec![arg("a"), arg("b")]] {
            let report = run(&args);
            assert_eq!((report.verdict, report.exit_code), (Verdict::Error, EXIT_USAGE_OR_IO));
            assert!(report.checks.is_empty());
        }
    }

    #[test]
    fn a_missing_file_is_a_usage_error() {
        let report = run(&[arg("/no/such/factum-harness-input")]);
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
    }

    /// A file that is not a ZIP: factum's own report says "not an AFF4 container"
    /// and the harness records an error from it (a fixture, not an experiment result).
    #[test]
    fn a_non_zip_file_is_reported_by_the_library_as_not_aff4() {
        let path = std::env::temp_dir().join(format!("factum-harness-test-{}.aff4", std::process::id()));
        std::fs::write(&path, b"this is not a zip archive").unwrap();
        let report = run(&[path.clone().into_os_string()]);
        let _ = std::fs::remove_file(&path);
        assert_eq!((report.verdict, report.exit_code), (Verdict::Error, EXIT_LIBRARY_ERROR));
        assert!(report.checks.iter().any(|c| c.name == "not_aff4" && c.outcome == "fail"));
        assert!(report.error.unwrap().contains("not an AFF4 container"));
    }
}
