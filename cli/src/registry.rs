//! Discover the published index separately from Buck2's exact-record replay.
use anyhow::{Context, Result, bail, ensure};
use flate2::read::MultiGzDecoder;
use semver::Version;
use serde::{
    Deserialize,
    de::{Error, MapAccess, SeqAccess, Visitor},
};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    env, fs,
    io::{Read, Write},
    path::{Path, PathBuf},
    time::Duration,
};

const LIMIT: u64 = 64 << 20;

pub type ReleaseRecords = BTreeMap<String, ReleaseRecord>;

/// A single entry accepted by `buck2 mod resolve --records`.
#[derive(serde::Serialize)]
#[serde(transparent)]
pub struct ReleaseRecord(serde_json::Map<String, Value>);

impl ReleaseRecord {
    fn from_registry(entry: Value) -> Result<Self> {
        let Value::Object(mut fields) = entry else {
            bail!("expected a registry entry object")
        };
        // Keep values intact, including malformed pins. Buck2 validates each
        // reachable record and compares it with previously locked inputs.
        fields.retain(|key, _| {
            matches!(
                key.as_str(),
                "url" | "sha256" | "strip_prefix" | "git" | "commit" | "deps" | "platform"
            )
        });
        Ok(Self(fields))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pointer {
    schema: String,
    sha256: String,
}

// serde_json::Value normally keeps the last occurrence of a repeated key.
struct Unique(Value);
impl<'de> Deserialize<'de> for Unique {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct Json;
        impl<'de> Visitor<'de> for Json {
            type Value = Unique;
            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a JSON value")
            }
            fn visit_bool<E>(self, v: bool) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_i64<E>(self, v: i64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_u64<E>(self, v: u64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_f64<E>(self, v: f64) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_unit<E>(self) -> Result<Unique, E> {
                Ok(Unique(Value::Null))
            }
            fn visit_str<E>(self, v: &str) -> Result<Unique, E> {
                Ok(Unique(v.into()))
            }
            fn visit_seq<S: SeqAccess<'de>>(self, mut seq: S) -> Result<Unique, S::Error> {
                let mut out = Vec::new();
                while let Some(Unique(v)) = seq.next_element()? {
                    out.push(v);
                }
                Ok(Unique(Value::Array(out)))
            }
            fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Unique, M::Error> {
                let mut out = serde_json::Map::new();
                while let Some((k, Unique(v))) = map.next_entry::<String, Unique>()? {
                    if out.insert(k.clone(), v).is_some() {
                        return Err(M::Error::custom(format!("duplicate registry key {k}")));
                    }
                }
                Ok(Unique(Value::Object(out)))
            }
        }
        d.deserialize_any(Json)
    }
}

fn hash(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}

fn unpack(bytes: &[u8], expected: &str) -> Result<ReleaseRecords> {
    ensure!(hash(bytes) == expected, "snapshot digest mismatch");
    let mut raw = Vec::new();
    MultiGzDecoder::new(bytes)
        .take(LIMIT + 1)
        .read_to_end(&mut raw)?;
    ensure!(raw.len() as u64 <= LIMIT, "registry archive too large");
    let mut archive = tar::Archive::new(raw.as_slice());
    let mut entries = archive.entries()?;
    let file = entries.next().context("empty registry archive")??;
    ensure!(
        file.header().entry_type().is_file()
            && file.size() <= LIMIT
            && file.path()?.as_ref() == Path::new("index.json"),
        "expected a regular index.json"
    );
    let Unique(Value::Object(records)) = serde_json::from_reader(file)? else {
        bail!("expected a registry object")
    };
    ensure!(
        entries.next().is_none(),
        "unexpected registry archive member"
    );
    records
        .into_iter()
        .map(|(key, entry)| {
            let record = ReleaseRecord::from_registry(entry)
                .with_context(|| format!("invalid registry entry {key}"))?;
            Ok((key, record))
        })
        .collect()
}

fn cache_dir() -> Result<PathBuf> {
    if let Some(dir) = env::var_os("BUCKMOD_CACHE") {
        return Ok(dir.into());
    }
    let root = env::var_os("XDG_CACHE_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|p| PathBuf::from(p).join(".cache")))
        .context("set BUCKMOD_CACHE")?;
    Ok(root.join("buckmod"))
}

fn save(path: &Path, data: &[u8]) -> Result<()> {
    let mut tmp = tempfile::NamedTempFile::new_in(path.parent().unwrap())?;
    tmp.write_all(data)?;
    tmp.persist(path)?;
    Ok(())
}

fn fetch(base: &str, offline: bool, pinned: Option<&str>) -> Result<Index> {
    let base = base.trim_end_matches('/');
    let uri: ureq::http::Uri = base.parse()?;
    let host = uri.host().context("registry URL needs a hostname")?;
    ensure!(
        base.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-._:/+~".contains(&b))
            && (uri.scheme_str() == Some("https")
                || uri.scheme_str() == Some("http") && matches!(host, "localhost" | "127.0.0.1")),
        "use HTTPS or a loopback registry"
    );
    let dir = cache_dir()?.join("registries").join(hash(base.as_bytes()));
    let pointer = dir.join("latest.json");
    let get = |path: &str, limit: u64| -> Result<Vec<u8>> {
        let mut cfg = ureq::Agent::config_builder()
            .user_agent("Buckmod/1 (registry client)")
            .timeout_global(Some(Duration::from_secs(60)))
            .max_redirects(0);
        if matches!(host, "localhost" | "127.0.0.1") {
            cfg = cfg.proxy(None)
        }
        let agent: ureq::Agent = cfg.build().into();
        let mut response = agent.get(format!("{base}/{path}")).call()?;
        ensure!(
            response.status().is_success(),
            "registry returned {}",
            response.status()
        );
        Ok(response
            .body_mut()
            .with_config()
            .limit(limit)
            .read_to_vec()?)
    };
    let mut refresh = None;
    let sha256 = if let Some(digest) = pinned {
        digest.to_owned()
    } else {
        let tip = if offline {
            fs::read(&pointer).context("no cached registry pointer")?
        } else {
            get("latest.json", 4096)?
        };
        let Pointer { schema, sha256 } = serde_json::from_slice(&tip)?;
        ensure!(schema == "buckmod.registry/v1", "invalid registry pointer");
        if !offline {
            refresh = Some(tip);
        }
        sha256
    };
    ensure!(valid_digest(&sha256, 64), "invalid snapshot digest");
    let file = dir.join(format!("{sha256}.tar.gz"));
    let cached = fs::read(&file)
        .ok()
        .filter(|data| data.len() as u64 <= LIMIT && hash(data) == sha256);
    let index = if let Some(data) = cached {
        unpack(&data, &sha256)?
    } else {
        ensure!(!offline, "missing or corrupt cached registry snapshot");
        let bytes = get(&format!("snapshots/{sha256}.tar.gz"), LIMIT)?;
        let index = unpack(&bytes, &sha256)?;
        fs::create_dir_all(&dir)?;
        save(&file, &bytes)?;
        index
    };
    if let Some(tip) = refresh {
        save(&pointer, &tip)?;
    }
    Ok(Index {
        records: index,
        digest: sha256,
    })
}

pub fn valid_digest(text: &str, len: usize) -> bool {
    text.len() == len
        && text
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

// Permit the short numeric releases used in private catalogs. Ignore pre-releases
// and build metadata when choosing a default, and keep the original spelling.
fn stable(s: &str) -> Option<Version> {
    let s = match s.split('.').count() {
        1 => format!("{s}.0.0"),
        2 => format!("{s}.0"),
        _ => s.to_owned(),
    };
    let v = Version::parse(&s).ok()?;
    (v.pre.is_empty() && v.build.is_empty()).then_some(v)
}

pub struct Index {
    pub records: ReleaseRecords,
    pub digest: String,
}
impl Index {
    pub fn load(url: &str, offline: bool, snapshot: Option<&str>) -> Result<Self> {
        fetch(url, offline, snapshot).with_context(|| format!("reading registry {url}"))
    }
    pub fn versions(&self, package: &str) -> Vec<&str> {
        let prefix = format!("{package}@");
        self.records
            .range(prefix.clone()..)
            .take_while(|(k, _)| k.starts_with(&prefix))
            .map(|(k, _)| &k[prefix.len()..])
            .collect()
    }
}

pub fn latest<'a>(versions: &[&'a str]) -> Option<&'a str> {
    versions
        .iter()
        .copied()
        .filter_map(|s| Some((stable(s)?, s)))
        .max()
        .map(|(_, s)| s)
}

pub fn newer(current: &str, latest: &str) -> bool {
    matches!((stable(current),stable(latest)),(Some(a),Some(b)) if a<b)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn order_releases() {
        assert_eq!(
            latest(&["2", "2.9", "2.10.1", "3.0.0-rc.1", "nightly"]),
            Some("2.10.1")
        );
        assert_eq!(latest(&["custom", "1.0.0+build"]), None);
        assert!(newer("1.9", "1.10"));
        assert!(!newer("1.9", "1.8"));
        assert!(!newer("1.0", "1.0.0"));
        assert!(!newer("nightly", "2"));
    }
    #[test]
    fn release_projection_preserves_exact_inputs() {
        let record = serde_json::json!({
            "url": "https://example.org/src.tar",
            "sha256": "a".repeat(64),
            "strip_prefix": "src",
            "deps": {"log": "org/log@1"},
            "platform": ["prelude"],
        });
        let mut catalog = record.clone();
        catalog["description"] = "index only".into();
        let projected = ReleaseRecord::from_registry(catalog).unwrap();
        assert_eq!(serde_json::to_value(projected).unwrap(), record);

        // An explicit null and an absent field have different meanings.
        let malformed = serde_json::json!({"git": "https://example.org/lib", "commit": null});
        let projected = ReleaseRecord::from_registry(malformed.clone()).unwrap();
        assert_eq!(serde_json::to_value(projected).unwrap(), malformed);
        assert!(ReleaseRecord::from_registry(Value::Null).is_err());
    }

    #[test]
    fn reject_duplicate_keys() {
        for input in [r#"{"a":1,"a":2}"#, r#"{"a":[{"b":true,"b":null}]}"#] {
            assert!(serde_json::from_str::<Unique>(input).is_err());
        }
    }
}
