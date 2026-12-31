//! Propose ordinary root overrides for conflicts in literal registry requirements.
use crate::{
    edit::{Manifest, Override, Pin},
    registry::ReleaseRecords,
    version,
};
use anyhow::{Context, Result, bail, ensure};
use std::collections::{BTreeMap, BTreeSet};

type Choices<'a> = BTreeMap<&'a str, &'a str>;
type Requests<'a> = BTreeMap<&'a str, BTreeSet<&'a str>>;

/// Record incoming requests before following a selected release's dependencies.
fn requests<'a>(
    manifest: &'a Manifest,
    overrides: &'a BTreeMap<String, Override>,
    records: &'a ReleaseRecords,
    choices: &Choices<'a>,
) -> Result<Requests<'a>> {
    let mut pending = Vec::new();
    let mut sources = BTreeSet::new();
    for entry in manifest.entries.values() {
        match &entry.pin {
            Pin::Registry {
                package, version, ..
            } => pending.push((package.as_str(), version.as_str())),
            Pin::Source { package, .. } => {
                sources.insert(package.as_str());
                if let Some(Override::Version(v)) = overrides.get(package) {
                    pending.push((package, v));
                }
            }
            Pin::Computed => bail!("edit computed dependencies by hand"),
        }
    }

    let mut requests = Requests::new();
    let mut seen = BTreeSet::new();
    while let Some((name, requested)) = pending.pop() {
        let selected = match overrides.get(name) {
            Some(Override::Version(pin)) => pin.as_str(),
            Some(Override::Opaque) => continue,
            None if sources.contains(name) => continue,
            Some(Override::Checkout) | None => {
                requests.entry(name).or_default().insert(requested);
                choices.get(name).copied().unwrap_or(requested)
            }
        };
        if !seen.insert((name, selected)) {
            continue;
        }
        let key = format!("{name}@{selected}");
        // Buck2 can supply additional records from producer locks or previous imports.
        if let Some(record) = records.get(&key) {
            pending.extend(
                record
                    .dependencies()
                    .with_context(|| format!("reading {key}"))?,
            );
        }
    }
    Ok(requests)
}

pub fn plan<'a>(
    manifest: &'a Manifest,
    records: &'a ReleaseRecords,
    upstream: bool,
) -> Result<Choices<'a>> {
    let overrides = manifest
        .overrides
        .as_ref()
        .context("edit computed overrides by hand")?;
    let mut choices = Choices::new();
    let mut current = requests(manifest, overrides, records, &choices)?;

    // A winner can discard a whole branch. Recheck conflicts after each selection
    // so that discarded requests cannot force an upgrade or an unused override.
    // The initial walk covers all candidates. A DAG settles at least one level per pass.
    for _ in 0..=current.len() {
        let mut next = Choices::new();
        let mut conflict = None;
        for (name, versions) in current {
            if versions.len() < 2 {
                continue;
            }
            let choice = if matches!(overrides.get(name), Some(Override::Checkout)) {
                Err(anyhow::anyhow!(
                    "a checkout preserves version requests. Edit the override by hand"
                ))
            } else {
                version::unify(&versions, upstream)
            };
            match choice {
                Ok(winner) => {
                    next.insert(name, winner);
                }
                Err(err) => {
                    conflict.get_or_insert_with(|| {
                        err.context(format!(
                            "Version conflict for {name} requested at {versions:?}"
                        ))
                    });
                }
            }
        }
        if next == choices {
            if let Some(err) = conflict {
                return Err(err);
            }
            for (name, version) in &choices {
                ensure!(
                    records.contains_key(&format!("{name}@{version}")),
                    "missing registry release {name}@{version}. Set an explicit override"
                );
            }
            return Ok(choices);
        }
        choices = next;
        current = requests(manifest, overrides, records, &choices)?;
    }
    bail!("version choices did not stabilize. Check for cycles and set explicit overrides")
}
