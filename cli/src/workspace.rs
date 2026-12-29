use crate::registry::Index;
use anyhow::{Context, Result, bail, ensure};
use similar::TextDiff;
use std::{
    env, fs,
    io::{self, IsTerminal, Write},
    path::Path,
    process::Command,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};
use tempfile::NamedTempFile;

fn confirm(old: &str, new: &str, dry_run: bool) -> Result<bool> {
    let diff = TextDiff::from_lines(old, new);
    print!(
        "{}",
        diff.unified_diff().header("a/MODULE.bzl", "b/MODULE.bzl")
    );
    io::stdout().flush()?;
    if dry_run {
        return Ok(false);
    }
    ensure!(
        io::stdin().is_terminal() && io::stdout().is_terminal(),
        "use --yes to apply or --dry-run to preview in a script"
    );
    eprint!("Apply this change and resolve dependencies? [y/N] ");
    io::stderr().flush()?;
    let mut answer = String::new();
    io::stdin().read_line(&mut answer)?;
    Ok(matches!(
        answer.trim().to_ascii_lowercase().as_str(),
        "y" | "yes"
    ))
}

fn read(path: &Path) -> Result<Option<Vec<u8>>> {
    match path.symlink_metadata() {
        Ok(meta) => {
            ensure!(meta.is_file(), "expected regular file {}", path.display());
            Ok(Some(fs::read(path)?))
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

fn replace(path: &Path, data: &[u8]) -> Result<()> {
    let mut tmp = NamedTempFile::new_in(path.parent().unwrap())?;
    tmp.write_all(data)?;
    if let Ok(meta) = path.metadata() {
        tmp.as_file().set_permissions(meta.permissions())?;
    }
    tmp.persist(path)?;
    Ok(())
}

pub fn apply(
    root: &Path,
    old: &str,
    new: &str,
    index: Option<&Index>,
    yes: bool,
    dry_run: bool,
) -> Result<()> {
    if old == new {
        eprintln!("No dependency changes.");
        return Ok(());
    }
    let manifest = root.join("MODULE.bzl");
    let lock = root.join(".buckconfig.d/modules.lock");
    let previous = read(&lock)?;
    if !yes && !confirm(old, new, dry_run)? {
        return Ok(());
    }

    // Serialize CLI writers and recheck the inputs after an interactive prompt.
    // Buck2 locks the workspace root while it installs modules.lock.
    let dir = root.join(".buckconfig.d");
    fs::create_dir_all(&dir)?;
    ensure!(
        dir.symlink_metadata()?.is_dir(),
        "expected .buckconfig.d to be a directory"
    );
    let guard = fs::File::open(dir)?;
    guard
        .try_lock()
        .context("another workspace edit is running")?;
    ensure!(
        read(&manifest)?.as_deref() == Some(old.as_bytes()) && read(&lock)? == previous,
        "workspace changed during editing, retry"
    );
    let launcher = if root.join("buck2").is_file() {
        root.join("buck2").into_os_string()
    } else {
        env::var_os("BUCK2").unwrap_or_else(|| "buck2".into())
    };
    let mod_cmd = |action: &str| {
        let mut cmd = Command::new(&launcher);
        cmd.current_dir(root).args(["mod", action]);
        cmd
    };
    let mut resolve = mod_cmd("resolve");
    let tmp;
    if let Some(index) = index {
        tmp = tempfile::tempdir_in(root)?;
        let path = tmp.path().join("records.json");
        serde_json::to_writer(fs::File::create(&path)?, &index.records)?;
        resolve.arg("--records").arg(path.strip_prefix(root)?);
    }
    // Keep the parent alive to restore both files if the foreground build
    // is interrupted. The child still receives terminal signals normally.
    let cancelled = Arc::new(AtomicBool::new(false));
    for signal in [signal_hook::consts::SIGINT, signal_hook::consts::SIGTERM] {
        signal_hook::flag::register(signal, Arc::clone(&cancelled))?;
    }
    replace(&manifest, new.as_bytes())?;
    let mut generated = None;
    let result = (|| -> Result<()> {
        ensure!(
            resolve.status().context("run buck2 mod resolve")?.success(),
            "mod resolve failed"
        );
        generated = read(&lock)?;
        ensure!(!cancelled.load(Ordering::Relaxed), "interrupted");
        ensure!(generated.is_some(), "resolver produced no lock");
        ensure!(
            mod_cmd("check")
                .status()
                .context("run buck2 mod check")?
                .success(),
            "mod check failed"
        );
        ensure!(
            !cancelled.load(Ordering::Relaxed)
                && read(&manifest)?.as_deref() == Some(new.as_bytes())
                && read(&lock)? == generated,
            "workspace changed while resolving"
        );
        Ok(())
    })();
    if let Err(error) = result {
        // Native mod resolve installs its lock only after successful resolution.
        if read(&manifest)?.as_deref() == Some(new.as_bytes()) {
            replace(&manifest, old.as_bytes())?;
        } else {
            eprintln!("MODULE.bzl changed during resolution. Keeping the concurrent edit.");
        }
        if generated.is_some() && generated != previous && read(&lock)? == generated {
            if let Some(original) = previous {
                replace(&lock, &original)?;
            } else {
                fs::remove_file(lock)?;
            }
        }
        bail!("{error:#}. Check MODULE.bzl and .buckconfig.d/modules.lock")
    }
    Ok(())
}
