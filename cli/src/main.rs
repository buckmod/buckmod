//! The CLI edits root declarations. The workspace resolver owns the graph.
mod edit;
mod registry;
mod workspace;

use anyhow::{Context, Result, bail, ensure};
use clap::{Args, Parser, Subcommand};
use edit::{Manifest, Pin};
use registry::{Index, latest, newer, valid_digest};
use std::{collections::BTreeSet, fs, path::PathBuf};

#[derive(Parser)]
#[command(about = "Manage direct dependencies in MODULE.bzl")]
struct Cli {
    /// Workspace root
    #[arg(short = 'C', long, default_value = ".", global = true)]
    project: PathBuf,
    /// Registry base URL
    #[arg(
        long,
        env = "BUCKMOD_REGISTRY",
        default_value = "https://registry.buckmod.dev",
        global = true
    )]
    registry: String,
    /// Look up short version pins under the workspace's [buckmod] owner
    #[arg(long, global = true)]
    owner: Option<String>,
    /// Reuse the last verified registry index. Buck2 may still fetch source cells.
    #[arg(long, global = true)]
    offline: bool,
    /// Apply edits directly and run the workspace resolver
    #[arg(short = 'y', long, global = true, conflicts_with = "dry_run")]
    yes: bool,
    /// Print the proposed MODULE.bzl patch and stop before invoking Buck2
    #[arg(long, global = true)]
    dry_run: bool,
    #[command(subcommand)]
    command: Action,
}

#[derive(Subcommand)]
enum Action {
    /// Add owner/package[@version] or a pinned source under a local name
    Add {
        package: String,
        /// Declare a development dependency
        #[arg(long)]
        dev: bool,
        /// Local name for a registry package
        #[arg(long = "as", value_name = "ALIAS")]
        alias: Option<String>,
        #[command(flatten)]
        source: Source,
    },
    /// Remove direct declarations by their keys or unique package identities
    Remove {
        #[arg(required = true)]
        names: Vec<String>,
    },
    /// Update selected declarations together, or all direct registry versions
    Update {
        #[arg(value_name = "NAME[@VERSION]")]
        names: Vec<String>,
        /// Replace a Git commit on one direct Git dependency
        #[arg(long, conflicts_with = "sha256")]
        rev: Option<String>,
        /// Replace the digest on one archive dependency
        #[arg(long)]
        sha256: Option<String>,
    },
    /// Compare direct declarations with published versions
    Outdated {
        #[arg(long)]
        json: bool,
    },
}

#[derive(Args)]
struct Source {
    /// Git repository URL
    #[arg(long, requires = "rev", conflicts_with_all = ["archive", "path"])]
    git: Option<String>,
    /// Full lowercase Git commit ID
    #[arg(long, requires = "git")]
    rev: Option<String>,
    /// HTTP archive URL
    #[arg(long, requires = "sha256", conflicts_with = "path")]
    archive: Option<String>,
    /// SHA-256 of the downloaded archive
    #[arg(long, requires = "archive")]
    sha256: Option<String>,
    /// Archive directory containing the module
    #[arg(long, requires = "archive")]
    strip_prefix: Option<String>,
    /// Workspace-relative directory
    #[arg(long)]
    path: Option<String>,
}

fn token(s: &str) -> bool {
    s.as_bytes()
        .first()
        .is_some_and(|b| b.is_ascii_alphanumeric() || *b == b'_')
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-+".contains(&b))
}

fn validate_hash(kind: &str, value: &str) -> Result<()> {
    ensure!(
        valid_digest(value, 64) || kind == "git" && valid_digest(value, 40),
        "expected a full lowercase {kind} digest"
    );
    Ok(())
}

impl Source {
    fn declaration(&self) -> Result<Option<(&'static str, String)>> {
        // JSON quoting also protects quotes and backslashes in Starlark strings.
        let quote = |s: &str| serde_json::to_string(s).unwrap();
        if let (Some(origin), Some(rev)) = (&self.git, &self.rev) {
            validate_hash("git", rev)?;
            return Ok(Some((
                "git",
                format!("git({}, commit = \"{rev}\")", quote(origin)),
            )));
        }
        if let (Some(url), Some(hash)) = (&self.archive, &self.sha256) {
            validate_hash("archive", hash)?;
            let prefix = self
                .strip_prefix
                .as_ref()
                .map(|s| format!(", strip_prefix = {}", quote(s)))
                .unwrap_or_default();
            return Ok(Some((
                "archive",
                format!("archive({}, sha256 = \"{hash}\"{prefix})", quote(url)),
            )));
        }
        if let Some(path) = &self.path {
            ensure!(
                path.split('/')
                    .all(|part| token(part) && !part.contains('+')),
                "expected a normalized project-relative path"
            );
            return Ok(Some(("local", format!("local({})", quote(path)))));
        }
        Ok(None)
    }
}

fn select(index: &Index, package: &str, version: Option<&str>) -> Result<String> {
    let versions = index.versions(package);
    let v = version.or_else(|| latest(&versions)).with_context(|| {
        format!("no stable release of {package}, choose an exact version from {versions:?}")
    })?;
    ensure!(
        token(v) && versions.contains(&v),
        "unavailable release {package}@{v}"
    );
    Ok(v.into())
}

fn outdated(manifest: &Manifest, index: Option<&Index>, json: bool) -> Result<()> {
    let mut rows = vec![];
    if !json {
        println!(
            "{:<12} {:<24} {:<30} {:<16} LATEST",
            "GROUP", "ALIAS", "PACKAGE", "CURRENT"
        );
    }
    for (name, e) in &manifest.entries {
        let (package, current, available, status) = match &e.pin {
            Pin::Registry {
                package, version, ..
            } => {
                let vs = index.context("missing registry index")?.versions(package);
                let status = match latest(&vs) {
                    Some(v) if newer(version, v) => "outdated",
                    _ if !vs.contains(&version.as_str()) => "unlisted",
                    Some(v) if v == version => "current",
                    _ => "pinned",
                };
                (package.as_str(), version.as_str(), vs, status)
            }
            Pin::Source { kind, value, .. } => (*kind, value.as_str(), vec![], "pinned"),
            Pin::Computed => ("expression", "-", vec![], "manual"),
        };
        let best = latest(&available);
        if json {
            rows.push(serde_json::json!({
                "group": e.group, "alias": name, "package": package,
                "current": current, "latest": best, "status": status,
                "available": available,
            }));
        } else {
            println!(
                "{:<12} {name:<24} {package:<30} {current:<16} {} ({status})",
                e.group,
                best.unwrap_or("-")
            );
            if matches!(status, "pinned" | "unlisted") && !available.is_empty() {
                println!("  available: {}", available.join(", "));
            }
        }
    }
    if json {
        println!("{}", serde_json::to_string_pretty(&rows)?);
    }
    Ok(())
}

fn update(
    manifest: &Manifest,
    names: Vec<String>,
    rev: Option<String>,
    sha256: Option<String>,
    load: impl Fn() -> Result<Index>,
) -> Result<(Vec<edit::Edit>, Option<Index>)> {
    let replace = rev
        .map(|v| ("git", v))
        .or_else(|| sha256.map(|v| ("archive", v)));
    ensure!(
        replace.is_none() || names.len() == 1,
        "source updates need one dependency"
    );
    let all = names.is_empty();
    let requests = if all {
        manifest
            .entries
            .iter()
            .filter(|(_, e)| matches!(e.pin, Pin::Registry { .. }))
            .map(|(name, _)| name.clone())
            .collect()
    } else {
        names
    };
    let mut selected = BTreeSet::new();
    let mut edits = vec![];
    let mut index = None;
    for request in &requests {
        let (name, exact) = split(request);
        let (key, entry) = manifest.find(name)?;
        ensure!(selected.insert(key), "duplicate request for {key}");
        if let Some((kind, digest)) = &replace {
            let Pin::Source {
                kind: actual,
                field,
                ..
            } = &entry.pin
            else {
                bail!("{key} is not a {kind} source")
            };
            ensure!(
                kind == actual && exact.is_none(),
                "expected a {kind} pin for {key}"
            );
            validate_hash(kind, digest)?;
            edits.push(manifest.replace(field, digest)?);
            continue;
        }
        let Pin::Registry {
            package,
            version,
            qualified,
            value,
        } = &entry.pin
        else {
            bail!("{key} requires an explicit source edit or a Git --rev or archive --sha256")
        };
        let fetched = match &index {
            Some(existing) => existing,
            None => index.insert(load()?),
        };
        let candidate = match select(fetched, package, exact) {
            Ok(v) => v,
            Err(e) if all => {
                eprintln!("Skipping {key}: {e}");
                continue;
            }
            Err(e) => return Err(e),
        };
        if exact.is_none() && !newer(version, &candidate) {
            if candidate != *version {
                eprintln!("Keeping {key}@{version}. Specify an exact version to change this pin.");
            }
            continue;
        }
        let next = if *qualified {
            format!("{package}@{candidate}")
        } else {
            candidate
        };
        edits.push(manifest.replace(value, &next)?);
    }
    Ok((edits, index))
}

fn run(cli: Cli) -> Result<()> {
    ensure!(!(cli.dry_run && cli.yes), "--dry-run conflicts with --yes");
    let root = cli.project.canonicalize()?;
    let src = fs::read_to_string(root.join("MODULE.bzl"))
        .context("read MODULE.bzl at the workspace root")?;
    let mut manifest = Manifest::parse(&src)?;
    if let Some(owner) = &cli.owner {
        ensure!(
            token(owner) && !owner.contains('+'),
            "invalid package owner"
        );
        // Only the lookup identity changes. Preserve bare versions in the source.
        for entry in manifest.entries.values_mut() {
            if let Pin::Registry {
                package,
                qualified: false,
                ..
            } = &mut entry.pin
            {
                *package = format!("{owner}/{package}");
            }
        }
    }
    let mut index = None;
    let load = || Index::load(&cli.registry, cli.offline);
    let mut edits = vec![];
    match cli.command {
        Action::Outdated { json } => {
            if manifest
                .entries
                .values()
                .any(|e| matches!(e.pin, Pin::Registry { .. }))
            {
                index = Some(load()?);
            }
            return outdated(&manifest, index.as_ref(), json);
        }
        Action::Add {
            package,
            dev,
            alias,
            source,
        } => {
            let (id, v) = split(&package);
            let name = alias
                .as_deref()
                .unwrap_or_else(|| id.rsplit('/').next().unwrap());
            ensure!(
                token(name) && !name.contains('+'),
                "invalid dependency name {name}"
            );
            ensure!(
                !manifest.entries.contains_key(name),
                "{name} already exists, use update"
            );
            let (helper, value) = if let Some((kind, text)) = source.declaration()? {
                ensure!(
                    id == name && v.is_none() && alias.is_none(),
                    "use add NAME for a direct source"
                );
                (Some(kind), text)
            } else {
                ensure!(
                    id.split('/').count() <= 2 && id.split('/').all(token) && !id.contains('+'),
                    "invalid package {id}"
                );
                let fetched = load()?;
                let lookup = match &cli.owner {
                    Some(owner) if !id.contains('/') => format!("{owner}/{id}"),
                    _ => id.to_owned(),
                };
                let version = select(&fetched, &lookup, v)?;
                index = Some(fetched);
                let request = if id.contains('/') {
                    format!("{id}@{version}")
                } else {
                    ensure!(id == name, "--as requires owner/package");
                    version
                };
                (None, format!("\"{request}\""))
            };
            edits = manifest.add(if dev { "dev_deps" } else { "deps" }, name, &value, helper)?;
        }
        Action::Remove { names } => {
            let mut selected = BTreeSet::new();
            for name in names {
                let (key, entry) = manifest.find(&name)?;
                ensure!(selected.insert(key), "duplicate request for {key}");
                edits.push(manifest.remove(entry)?);
            }
        }
        Action::Update { names, rev, sha256 } => {
            (edits, index) = update(&manifest, names, rev, sha256, load)?;
        }
    }
    let proposed = edit::apply(&src, edits)?;
    workspace::apply(&root, &src, &proposed, index.as_ref(), cli.yes, cli.dry_run)
}

fn split(s: &str) -> (&str, Option<&str>) {
    s.split_once('@')
        .map_or((s, None), |(name, v)| (name, Some(v)))
}

fn main() -> std::process::ExitCode {
    match run(Cli::parse()) {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("buckmod: {e:#}");
            std::process::ExitCode::FAILURE
        }
    }
}
