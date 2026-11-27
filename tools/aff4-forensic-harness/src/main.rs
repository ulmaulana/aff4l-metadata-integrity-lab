//! aff4-forensic-harness: runs `aff4_forensic::audit_image` (aff4-forensic
//! 0.1.2) on one container and prints exactly one JSON object on stdout.
//!
//! Usage: `aff4-forensic-harness <container-path>`
//!
//! Exit codes: 0 the library ran (verdict valid or invalid), 2 usage error or
//! unreadable input path, 3 the library returned an error or panicked.
//!
//! The harness is a measuring wrapper around a verifier under test. It calls
//! the library's only verification entry point and reports what came back; it
//! adds no checks, skips none and never turns an error into a verdict.

use std::ffi::OsString;
use std::fs::File;
use std::path::Path;
use std::process::ExitCode;

mod report;

use report::{FindingView, Report, EXIT_USAGE_OR_IO};

const USAGE: &str = "usage: aff4-forensic-harness <container-path>";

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
    audit(path)
}

/// Reject a path the library could not even open, so that an I/O problem of
/// the run itself is not reported as a verdict of the library.
fn check_readable(path: &Path) -> Result<(), String> {
    let metadata = std::fs::metadata(path)
        .map_err(|e| format!("cannot read {}: {e}", path.display()))?;
    if !metadata.is_file() {
        return Err(format!("{} is not a regular file", path.display()));
    }
    File::open(path).map_err(|e| format!("cannot open {}: {e}", path.display()))?;
    Ok(())
}

/// Call the library and map its result, unchanged, to a report.
fn audit(path: &Path) -> Report {
    match std::panic::catch_unwind(|| aff4_forensic::audit_image(path)) {
        Ok(Ok(findings)) => {
            let views: Vec<FindingView> = findings.iter().map(view).collect();
            Report::from_findings(&views)
        }
        Ok(Err(error)) => Report::from_library_error(&error.to_string()),
        Err(payload) => Report::from_library_panic(&panic_message(payload.as_ref())),
    }
}

fn view(finding: &aff4_forensic::Finding) -> FindingView {
    FindingView {
        code: finding.code.to_string(),
        severity: finding.severity.map(|severity| severity.to_string()),
        note: finding.note.clone(),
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
    //! End-to-end tests through the real library. The containers are synthetic
    //! fixtures written by `stored_zip` below, labeled as such; none of them is
    //! a reference image or a result of the experiment.

    use super::*;
    use crate::report::{Report, EXIT_LIBRARY_ERROR, EXIT_RAN, EXIT_USAGE_OR_IO};
    use serde_json::Value;
    use std::ffi::OsString;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU32, Ordering};

    /// SHA-256 of 512 zero bytes, computed with Python's hashlib on 2026-11-27.
    const SHA256_OF_512_ZEROS: &str =
        "076a27c79e5ace2a3d47f9dd2e83e4ff6ea8872b3c2218f66c92b89b55f36560";

    /// A temporary file removed when dropped.
    struct TempFile(PathBuf);

    impl TempFile {
        fn with_bytes(tag: &str, bytes: &[u8]) -> Self {
            static COUNTER: AtomicU32 = AtomicU32::new(0);
            let n = COUNTER.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!(
                "aff4-forensic-harness-test-{}-{tag}-{n}.aff4",
                std::process::id()
            ));
            std::fs::write(&path, bytes).expect("write fixture");
            TempFile(path)
        }

        fn arg(&self) -> OsString {
            self.0.clone().into_os_string()
        }
    }

    impl Drop for TempFile {
        fn drop(&mut self) {
            let _ = std::fs::remove_file(&self.0);
        }
    }

    /// CRC-32 (IEEE 802.3, reflected, polynomial 0xEDB88320), as ZIP uses it.
    fn crc32(data: &[u8]) -> u32 {
        let mut crc = 0xFFFF_FFFFu32;
        for &byte in data {
            crc ^= u32::from(byte);
            for _ in 0..8 {
                let mask = (crc & 1).wrapping_neg();
                crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
            }
        }
        !crc
    }

    /// A ZIP archive with Stored members, no extra fields and no comment.
    fn stored_zip(members: &[(&str, &[u8])]) -> Vec<u8> {
        let mut out = Vec::new();
        let mut central = Vec::new();
        for (name, data) in members {
            let offset = u32::try_from(out.len()).expect("small fixture");
            let crc = crc32(data);
            let size = u32::try_from(data.len()).expect("small fixture");
            let name_len = u16::try_from(name.len()).expect("short name");
            // local file header
            out.extend_from_slice(&0x0403_4b50u32.to_le_bytes());
            out.extend_from_slice(&20u16.to_le_bytes()); // version needed
            out.extend_from_slice(&0u16.to_le_bytes()); // flags
            out.extend_from_slice(&0u16.to_le_bytes()); // method: stored
            out.extend_from_slice(&0u16.to_le_bytes()); // time
            out.extend_from_slice(&0x0021u16.to_le_bytes()); // date 1980-01-01
            out.extend_from_slice(&crc.to_le_bytes());
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&name_len.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes()); // extra length
            out.extend_from_slice(name.as_bytes());
            out.extend_from_slice(data);
            // central directory header
            central.extend_from_slice(&0x0201_4b50u32.to_le_bytes());
            central.extend_from_slice(&20u16.to_le_bytes()); // version made by
            central.extend_from_slice(&20u16.to_le_bytes()); // version needed
            central.extend_from_slice(&0u16.to_le_bytes()); // flags
            central.extend_from_slice(&0u16.to_le_bytes()); // method
            central.extend_from_slice(&0u16.to_le_bytes()); // time
            central.extend_from_slice(&0x0021u16.to_le_bytes()); // date
            central.extend_from_slice(&crc.to_le_bytes());
            central.extend_from_slice(&size.to_le_bytes());
            central.extend_from_slice(&size.to_le_bytes());
            central.extend_from_slice(&name_len.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes()); // extra length
            central.extend_from_slice(&0u16.to_le_bytes()); // comment length
            central.extend_from_slice(&0u16.to_le_bytes()); // disk number
            central.extend_from_slice(&0u16.to_le_bytes()); // internal attributes
            central.extend_from_slice(&0u32.to_le_bytes()); // external attributes
            central.extend_from_slice(&offset.to_le_bytes());
            central.extend_from_slice(name.as_bytes());
        }
        let cd_offset = u32::try_from(out.len()).expect("small fixture");
        let cd_size = u32::try_from(central.len()).expect("small fixture");
        let count = u16::try_from(members.len()).expect("few members");
        out.extend_from_slice(&central);
        out.extend_from_slice(&0x0605_4b50u32.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes()); // this disk
        out.extend_from_slice(&0u16.to_le_bytes()); // disk with the central directory
        out.extend_from_slice(&count.to_le_bytes());
        out.extend_from_slice(&count.to_le_bytes());
        out.extend_from_slice(&cd_size.to_le_bytes());
        out.extend_from_slice(&cd_offset.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes()); // comment length
        out
    }

    /// A direct aff4:ImageStream fixture: one 512-byte chunk of zeros in one
    /// bevy, with one declared SHA-256 `aff4:hash`.
    fn image_stream_fixture(declared_sha256: &str) -> Vec<u8> {
        let turtle = format!(
            "@prefix aff4: <http://aff4.org/Schema#> .\n\
             <aff4://fixture-stream> rdf:type aff4:ImageStream ; aff4:size 512 ; \
             aff4:chunkSize 512 ; aff4:chunksInSegment 1 ; \
             aff4:compressionMethod aff4:NullCompressor ; \
             aff4:hash \"{declared_sha256}\"^^aff4:SHA256 .\n"
        );
        let mut index = 0u64.to_le_bytes().to_vec();
        index.extend_from_slice(&512u32.to_le_bytes());
        let chunk = [0u8; 512];
        stored_zip(&[
            ("information.turtle", turtle.as_bytes()),
            ("fixture-stream/00000000", &chunk[..]),
            ("fixture-stream/00000000.index", index.as_slice()),
        ])
    }

    /// An AFF4-L fixture shaped like the lab's containers: one aff4:FileImage
    /// stored as a ZipSegment named by its ARN, no ImageStream and no Map.
    fn logical_fixture() -> Vec<u8> {
        let content = b"fixture evidence\n";
        let turtle = "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n\
             @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\
             @prefix aff4: <http://aff4.org/Schema#> .\n\
             <aff4://00000000-0000-4000-8000-000000000001>\n    a aff4:ZipVolume ;\n    \
             aff4:contains <aff4://00000000-0000-4000-8000-000000000002> .\n\
             <aff4://00000000-0000-4000-8000-000000000002>\n    \
             a aff4:FileImage , aff4:Image , aff4:ZipSegment ;\n    \
             aff4:size \"17\"^^xsd:long .\n";
        stored_zip(&[
            ("information.turtle", turtle.as_bytes()),
            ("aff4://00000000-0000-4000-8000-000000000002", &content[..]),
        ])
    }

    fn json(report: &Report) -> Value {
        serde_json::from_str(&report.to_json_line()).expect("valid JSON")
    }

    #[test]
    fn crc32_matches_the_standard_check_value() {
        assert_eq!(crc32(b"123456789"), 0xCBF4_3926);
    }

    #[test]
    fn no_argument_is_a_usage_error() {
        let report = run(&[]);
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
        assert_eq!(json(&report)["verdict"], "error");
    }

    #[test]
    fn two_arguments_are_a_usage_error() {
        let report = run(&[OsString::from("a"), OsString::from("b")]);
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
    }

    #[test]
    fn missing_file_is_an_io_error_and_the_library_is_not_called() {
        let missing = std::env::temp_dir().join("aff4-forensic-harness-test-does-not-exist.aff4");
        let report = run(&[missing.into_os_string()]);
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
        assert!(report.checks.is_empty());
    }

    #[test]
    fn directory_is_an_io_error() {
        let report = run(&[std::env::temp_dir().into_os_string()]);
        assert_eq!(report.exit_code, EXIT_USAGE_OR_IO);
    }

    #[test]
    fn non_zip_input_is_a_library_error() {
        let file = TempFile::with_bytes("not-zip", &[0u8; 1024]);
        let report = run(&[file.arg()]);
        assert_eq!(report.exit_code, EXIT_LIBRARY_ERROR);
        let value = json(&report);
        assert_eq!(value["verdict"], "error");
        assert!(value["error"].is_string());
    }

    #[test]
    fn image_stream_with_matching_hash_is_valid() {
        let file = TempFile::with_bytes("match", &image_stream_fixture(SHA256_OF_512_ZEROS));
        let report = run(&[file.arg()]);
        assert_eq!(report.exit_code, EXIT_RAN);
        let value = json(&report);
        assert_eq!(value["verdict"], "valid", "{value}");
        assert_eq!(value["checks"].as_array().expect("checks").len(), 1);
    }

    #[test]
    fn image_stream_with_wrong_hash_is_invalid_with_a_mismatch_finding() {
        let wrong = "00".repeat(32);
        let file = TempFile::with_bytes("mismatch", &image_stream_fixture(&wrong));
        let report = run(&[file.arg()]);
        assert_eq!(report.exit_code, EXIT_RAN);
        let value = json(&report);
        assert_eq!(value["verdict"], "invalid", "{value}");
        let checks = value["checks"].as_array().expect("checks");
        assert!(checks
            .iter()
            .any(|c| c["name"] == "AFF4-HASH-MISMATCH" && c["outcome"] == "finding"));
    }

    /// Expected from source reading (aff4 0.2.6 `src/meta.rs` lines 90-94):
    /// `audit_image` opens the container with `Aff4Reader`, which needs an
    /// aff4:ImageStream or aff4:Map, so a ZipSegment-only AFF4-L container is
    /// refused. If this test fails, the capability table of aff4-forensic
    /// 0.1.2 must be revisited.
    #[test]
    fn zip_segment_logical_container_is_refused_by_the_library() {
        let file = TempFile::with_bytes("logical", &logical_fixture());
        let report = run(&[file.arg()]);
        assert_eq!(report.exit_code, EXIT_LIBRARY_ERROR);
        let value = json(&report);
        assert_eq!(value["verdict"], "error", "{value}");
        let error = value["error"].as_str().expect("error string");
        assert!(error.contains("ImageStream"), "{error}");
    }
}
