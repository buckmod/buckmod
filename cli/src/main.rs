//! The CLI edits root declarations. The workspace resolver owns the graph.
mod edit;
mod registry;
mod unify;
mod version;
mod workspace;

use anyhow::{Context, Result, bail, ensure};
use clap::{Args, Parser, Subcommand};
use edit::{Manifest, Pin};
use registry::{Index, valid_digest};
use std::{collections::BTreeSet, fs, path::PathBuf};
use version::{candidates, latest};

#[derive(Parser)]
#[command(
    version,
    about = "Manage dependencies and root overrides in MODULE.bzl"
)]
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
    /// Resolve the workspace with records from one verified registry snapshot
    Sync {
        /// Use an immutable snapshot instead of latest.json
        #[arg(long)]
        snapshot: Option<String>,
    },
    /// Add the latest numeric release, an exact owner/package@version, or a pinned source
    Add {
        package: String,
        /// Allow conflicting registry requests to unify across upstream releases
        #[arg(long, conflicts_with_all = ["git", "archive", "path"])]
        upstream: bool,
        /// Declare a development dependency
        #[arg(long)]
        dev: bool,
        /// Local name for this direct dependency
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
    /// Update direct dependencies, keeping four-part pins on the same upstream release
    Update {
        #[arg(value_name = "NAME[@VERSION]")]
        names: Vec<String>,
        /// Allow upstream upgrades and unify conflicts across upstream releases
        #[arg(long, conflicts_with_all = ["rev", "sha256"])]
        upstream: bool,
        /// Replace a Git commit on one direct Git dependency
        #[arg(long, conflicts_with = "sha256")]
        rev: Option<String>,
        /// Replace the digest on one archive dependency
        #[arg(long)]
        sha256: Option<String>,
    },
    /// Resolve packaging revision conflicts by adding exact root overrides
    Unify {
        /// Allow conflicting registry requests to unify across upstream releases
        #[arg(long)]
        upstream: bool,
    },
    /// Show available packaging revisions and upstream releases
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
    fn declaration(&self, package: Option<&str>) -> Result<Option<String>> {
        // JSON quoting also protects quotes and backslashes in Starlark strings.
        let quote = |s: &str| serde_json::to_string(s).unwrap();
        let package = package
            .map(|name| format!(", package = {}", quote(name)))
            .unwrap_or_default();
        if let (Some(origin), Some(rev)) = (&self.git, &self.rev) {
            validate_hash("git", rev)?;
            return Ok(Some(format!(
                "git({}, commit = \"{rev}\"{package})",
                quote(origin)
            )));
        }
        if let (Some(url), Some(hash)) = (&self.archive, &self.sha256) {
            validate_hash("archive", hash)?;
            let prefix = self
                .strip_prefix
                .as_ref()
                .map(|s| format!(", strip_prefix = {}", quote(s)))
                .unwrap_or_default();
            return Ok(Some(format!(
                "archive({}, sha256 = \"{hash}\"{prefix}{package})",
                quote(url)
            )));
        }
        if let Some(path) = &self.path {
            ensure!(
                path.split('/')
                    .all(|part| token(part) && !part.contains('+')),
                "expected a normalized project-relative path"
            );
            return Ok(Some(format!("local({}{package})", quote(path))));
        }
        Ok(None)
    }
}

fn select(package: &str, versions: &[&str], version: Option<&str>) -> Result<String> {
    let v = version.or_else(|| latest(versions)).with_context(|| {
        format!("no numeric release of {package}, choose an exact version from {versions:?}")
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
            "{:<12} {:<24} {:<30} {:<16} {:<16} UPSTREAM",
            "GROUP", "ALIAS", "PACKAGE", "CURRENT", "REVISION"
        );
    }
    for (name, e) in &manifest.entries {
        let (package, current, available, choices, status) = match &e.pin {
            Pin::Registry {
                package, version, ..
            } => {
                let vs = index.context("missing registry index")?.versions(package);
                let choices = candidates(version, &vs);
                let status = if choices.target(false).is_some() {
                    "outdated"
                } else if !vs.contains(&version.as_str()) {
                    "unlisted"
                } else if choices.upstream.is_some() {
                    "upstream"
                } else if choices.latest == Some(version.as_str()) {
                    "current"
                } else {
                    "pinned"
                };
                (package.as_str(), version.as_str(), vs, choices, status)
            }
            Pin::Source { package, value, .. } => (
                package.as_str(),
                value.as_str(),
                vec![],
                Default::default(),
                "pinned",
            ),
            Pin::Computed => ("expression", "-", vec![], Default::default(), "manual"),
        };
        if json {
            rows.push(serde_json::json!({
                "group": e.group, "alias": name, "package": package,
                "current": current, "latest": choices.latest, "status": status,
                "revision": choices.revision, "upstream": choices.upstream,
                "available": available,
            }));
        } else {
            println!(
                "{:<12} {name:<24} {package:<30} {current:<16} {:<16} {} ({status})",
                e.group,
                choices.revision.unwrap_or("-"),
                choices.upstream.unwrap_or("-")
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
    upstream: bool,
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
        let versions = fetched.versions(package);
        let candidate = if exact.is_some() {
            select(package, &versions, exact)?
        } else {
            let choices = candidates(version, &versions);
            ensure!(
                all || choices.latest.is_some(),
                "no numeric release of {package}, choose an exact version from {versions:?}"
            );
            let Some(target) = choices.target(upstream) else {
                if let Some(next) = choices.upstream {
                    eprintln!("Keeping {key}@{version}. Use --upstream to select {next}.");
                } else if choices.latest != Some(version.as_str()) {
                    eprintln!(
                        "Keeping {key}@{version}. Specify an exact version to change this pin."
                    );
                }
                continue;
            };
            target.to_owned()
        };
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
    if let Action::Sync { snapshot } = &cli.command {
        ensure!(
            !cli.dry_run,
            "sync installs a lock. Use mod graph to inspect the current graph"
        );
        let index = Index::load(&cli.registry, cli.offline, snapshot.as_deref())?;
        workspace::apply(&root, &src, &src, Some(&index.records), true, false)?;
        println!("{}", index.digest);
        return Ok(());
    }
    let manifest = Manifest::parse(&src)?;
    let upstream = match &cli.command {
        Action::Add { upstream, .. }
        | Action::Update { upstream, .. }
        | Action::Unify { upstream } => *upstream,
        _ => false,
    };
    let mut index = None;
    let load = || Index::load(&cli.registry, cli.offline, None);
    let mut edits = vec![];
    match cli.command {
        Action::Sync { .. } => unreachable!(),
        Action::Outdated { json } => {
            if manifest.has_registry() {
                index = Some(load()?);
            }
            return outdated(&manifest, index.as_ref(), json);
        }
        Action::Add {
            package,
            dev,
            alias,
            source,
            ..
        } => {
            let (id, v) = split(&package);
            ensure!(
                id.split('/').count() <= 2 && id.split('/').all(token) && !id.contains('+'),
                "invalid package {id}"
            );
            let name = alias
                .as_deref()
                .unwrap_or_else(|| id.rsplit('/').next().unwrap());
            ensure!(
                token(name) && !name.contains('+'),
                "invalid dependency name {name}"
            );
            let value = if let Some(text) = source.declaration((id != name).then_some(id))? {
                ensure!(v.is_none(), "use a package name with a direct source");
                text
            } else {
                let fetched = load()?;
                let version = select(id, &fetched.versions(id), v)?;
                index = Some(fetched);
                let request = if id != name {
                    format!("{id}@{version}")
                } else {
                    version
                };
                format!("\"{request}\"")
            };
            edits = manifest.add(if dev { "dev_deps" } else { "deps" }, name, &value)?;
        }
        Action::Remove { names } => {
            let mut selected = BTreeSet::new();
            for name in names {
                let (key, entry) = manifest.find(&name)?;
                ensure!(selected.insert(key), "duplicate request for {key}");
                edits.push(manifest.remove(entry)?);
            }
        }
        Action::Update {
            names, rev, sha256, ..
        } => {
            (edits, index) = update(&manifest, names, upstream, rev, sha256, load)?;
        }
        Action::Unify { .. } => {
            ensure!(
                manifest.can_unify(),
                "unify requires literal dependencies and override keys"
            );
            if manifest.has_registry() {
                index = Some(load()?);
            }
        }
    }
    let mut proposed = edit::apply(&src, edits)?;
    if let Some(index) = &index {
        let edited = Manifest::parse(&proposed)?;
        if edited.can_unify() {
            let pins = unify::plan(&edited, &index.records, upstream)?;
            if !pins.is_empty() {
                proposed = edit::apply(&proposed, edited.add_overrides(&pins)?)?;
            }
        } else {
            eprintln!("Skipping automatic overrides for computed declarations.");
        }
    }
    if proposed == src {
        eprintln!("No dependency changes.");
        return Ok(());
    }
    workspace::apply(
        &root,
        &src,
        &proposed,
        index.as_ref().map(|i| &i.records),
        cli.yes,
        cli.dry_run,
    )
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
