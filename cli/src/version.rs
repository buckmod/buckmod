//! Numeric versions guide manifest edits. The resolver always receives exact strings.

use anyhow::{Result, bail, ensure};
use std::collections::{BTreeMap, BTreeSet};

fn numeric(text: &str) -> Option<[u64; 4]> {
    let mut parts = [0; 4];
    for (i, part) in text.split('.').enumerate() {
        if !part.bytes().all(|b| b.is_ascii_digit()) || (part.len() > 1 && part.starts_with('0')) {
            return None;
        }
        *parts.get_mut(i)? = part.parse().ok()?;
    }
    Some(parts)
}

fn releases<'a>(versions: &[&'a str]) -> impl Iterator<Item = ([u64; 4], &'a str)> {
    versions.iter().filter_map(|&s| Some((numeric(s)?, s)))
}

pub fn latest<'a>(versions: &[&'a str]) -> Option<&'a str> {
    releases(versions).max().map(|(_, s)| s)
}

/// Pick the greatest exact request. Every competing version must be comparable.
pub fn unify<'a>(versions: &BTreeSet<&'a str>, upstream: bool) -> Result<&'a str> {
    let mut requests = BTreeMap::new();
    for &version in versions {
        let Some(parts) = numeric(version) else {
            bail!("set a manual override for non-numeric version {version:?}");
        };
        if let Some(spelling) = requests.insert(parts, version) {
            bail!("{spelling} and {version} compare equal. Set an explicit override");
        }
    }
    let (highest, &winner) = requests.last_key_value().expect("conflicting requests");
    ensure!(
        upstream
            || requests
                .iter()
                .all(|(n, v)| n[..3] == highest[..3] && v.matches('.').count() == 3),
        "automatic unification requires four-part pins with the same upstream version. Review with --upstream or set an explicit override"
    );
    Ok(winner)
}

#[derive(Default)]
pub struct Candidates<'a> {
    pub latest: Option<&'a str>,
    pub revision: Option<&'a str>,
    pub upstream: Option<&'a str>,
    automatic: Option<&'a str>,
}

impl<'a> Candidates<'a> {
    pub fn target(&self, allow_upstream: bool) -> Option<&'a str> {
        if allow_upstream {
            self.upstream.or(self.automatic)
        } else {
            self.automatic
        }
    }
}

pub fn candidates<'a>(current: &str, versions: &[&'a str]) -> Candidates<'a> {
    let best = releases(versions).max();
    let mut result = Candidates {
        latest: best.map(|(_, s)| s),
        ..Default::default()
    };
    let Some(pin) = numeric(current) else {
        return result;
    };
    if current.matches('.').count() == 3 {
        let revision = releases(versions)
            .filter(|(n, s)| n[..3] == pin[..3] && s.matches('.').count() == 3)
            .max();
        result.revision = revision.map(|(_, s)| s);
        result.automatic = revision.filter(|(n, _)| *n > pin).map(|(_, s)| s);
        result.upstream = best.filter(|(n, _)| n[..3] > pin[..3]).map(|(_, s)| s);
    } else {
        result.upstream = best.filter(|(n, _)| *n > pin).map(|(_, s)| s);
        result.automatic = result.upstream;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unify_only_comparable_requests() {
        for (a, b, winner, requires_upstream) in [
            ("12.2.1.9", "12.2.1.10", "12.2.1.10", false),
            ("2025.11.5.3", "2025.11.5.1", "2025.11.5.3", false),
            ("2025.11.5.3", "2026.1.1.1", "2026.1.1.1", true),
            ("1.2.3.99", "1.2.4.1", "1.2.4.1", true),
            ("1.2.3", "1.2.3.1", "1.2.3.1", true),
            ("2", "10", "10", true),
        ] {
            let requests = BTreeSet::from([a, b]);
            assert_eq!(unify(&requests, true).unwrap(), winner);
            assert_eq!(unify(&requests, false).is_err(), requires_upstream);
        }
        for version in ["1.0", "1.0.0.0", "1-rc1", "01.2.3.4", "1.2.3.4.5"] {
            assert!(unify(&BTreeSet::from(["1", version]), true).is_err());
        }
    }

    #[test]
    fn numeric_order_preserves_catalog_spelling() {
        assert_eq!(
            latest(&["2", "2.9", "2.10.1", "3.0.0-rc.1", "nightly"]),
            Some("2.10.1")
        );
        assert_eq!(
            latest(&["2.9.9.99", "2.10", "2.10.0.2", "2.10.0.10"]),
            Some("2.10.0.10")
        );
        assert_eq!(
            latest(&["2025.11.5.1", "2026.1.1.1", "2025.11.5.10"]),
            Some("2026.1.1.1")
        );
        assert_eq!(candidates("1.9", &["1.10"]).target(false), Some("1.10"));
        assert_eq!(candidates("1.0", &["1.0.0"]).target(false), None);
        assert_eq!(candidates("1.0.0.0", &["1.0.0", "2"]).target(false), None);
    }

    #[test]
    fn non_numeric_pins_require_explicit_selection() {
        for version in [
            "",
            "1.",
            "1..1",
            "01",
            "1.02.3.4",
            "1.2.3.04",
            "+1",
            "1.0.0+build",
            "1.0.0-1",
            "1.0.0.1-rc",
            "1.2.3.4.5",
            "nightly",
            "18446744073709551616",
        ] {
            assert_eq!(latest(&[version]), None, "{version}");
            assert_eq!(
                candidates(version, &["2.0.0.1"]).target(true),
                None,
                "{version}"
            );
        }
    }

    #[test]
    fn only_four_part_pins_hold_the_upstream_version() {
        let versions = ["12.1.1.10", "12.1.1.2", "12.1.2.1", "12.1.1.1"];
        let picks = candidates("12.1.1.1", &versions);
        assert_eq!(picks.target(false), Some("12.1.1.10"));
        assert_eq!(picks.target(true), Some("12.1.2.1"));
        assert_eq!(
            candidates("12.1.1", &versions).target(false),
            Some("12.1.2.1")
        );
        assert_eq!(
            candidates("12.1.1.2", &["12.1.1.10"]).target(true),
            Some("12.1.1.10")
        );
        let missing = candidates("12.1.1.12", &versions);
        assert_eq!(missing.target(false), None);
        assert_eq!(missing.target(true), Some("12.1.2.1"));
        assert_eq!(candidates("13.0.0.1", &versions).target(true), None);
    }
}
