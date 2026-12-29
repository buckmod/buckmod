//! Locate literal entries in the root module call. All edits use original byte offsets.
use anyhow::{Context, Result, bail, ensure};
use starlark_syntax::{
    codemap::Span,
    syntax::{AstModule, Dialect, DialectTypes, ast::*, top_level_stmts::top_level_stmts},
};
use std::{collections::BTreeMap, ops::Range};

pub type Edit = (Range<usize>, String);

#[derive(Debug)]
pub enum Pin {
    Registry {
        package: String,
        version: String,
        qualified: bool,
        value: Range<usize>,
    },
    Source {
        package: String,
        kind: &'static str,
        value: String,
        field: Range<usize>,
    },
    Computed,
}
pub struct Entry {
    pub group: &'static str,
    pub pin: Pin,
    span: Range<usize>,
}

pub struct Manifest<'a> {
    src: &'a str,
    pub entries: BTreeMap<String, Entry>,
    groups: BTreeMap<&'static str, Range<usize>>,
    call: Range<usize>,
    helpers: BTreeMap<String, String>,
    import: Option<usize>,
    comments: Vec<Range<usize>>,
}

fn range(span: Span) -> Range<usize> {
    span.begin().get() as usize..span.end().get() as usize
}

fn literal(e: &AstExpr) -> Option<&str> {
    match &e.node {
        Expr::Literal(AstLiteral::String(s)) => Some(&s.node),
        _ => None,
    }
}

fn pin(name: &str, expr: &AstExpr, helpers: &BTreeMap<String, String>) -> Option<Pin> {
    if let Some(s) = literal(expr) {
        let (package, version) = s.split_once('@').unwrap_or((name, s));
        return Some(Pin::Registry {
            package: package.into(),
            version: version.into(),
            qualified: s.contains('@'),
            value: range(expr.span),
        });
    }
    let Expr::Call(c, args) = &expr.node else {
        return None;
    };
    let Expr::Identifier(id) = &c.node else {
        return None;
    };
    let kind = match helpers.get(&id.node.ident)?.as_str() {
        "git" => "git",
        "archive" => "archive",
        "local" => "local",
        _ => return None,
    };
    let mut field = None;
    let mut package = name;
    for arg in &args.args {
        match &arg.node {
            Argument::Named(n, v) if n.node.as_str() == "package" => package = literal(v)?,
            Argument::Named(n, v)
                if matches!(
                    (kind, n.node.as_str()),
                    ("git", "commit") | ("archive", "sha256") | ("local", "path")
                ) =>
            {
                field = Some(v)
            }
            Argument::Positional(v) if kind == "local" => field = Some(v),
            Argument::Named(_, v) | Argument::Positional(v) => {
                literal(v)?;
            }
            _ => return None,
        }
    }
    let field = field?;
    Some(Pin::Source {
        package: package.into(),
        kind,
        value: literal(field)?.into(),
        field: range(field.span),
    })
}

impl<'a> Manifest<'a> {
    pub fn parse(src: &'a str) -> Result<Self> {
        let ast = AstModule::parse(
            "MODULE.bzl",
            src.into(),
            &Dialect {
                enable_keyword_only_arguments: true,
                enable_types: DialectTypes::ParseOnly,
                enable_load_reexport: false,
                enable_top_level_stmt: true,
                ..Dialect::Standard
            },
        )
        .map_err(|e| anyhow::anyhow!("{e}"))?;
        let mut imports = BTreeMap::new();
        let mut import = None;
        let mut call = None;
        for stmt in top_level_stmts(ast.statement()) {
            match &stmt.node {
                Stmt::Load(load)
                    if matches!(
                        load.module.node.as_str(),
                        "@buckmod//:defs.bzl" | "//:defs.bzl"
                    ) =>
                {
                    for arg in &load.args {
                        imports.insert(arg.local.node.ident.clone(), arg.their.node.clone());
                        if arg.their.node == "module" {
                            import = Some(arg.span().end().get() as usize);
                        }
                    }
                }
                Stmt::Assign(a) if matches!(&a.lhs.node, AssignTarget::Identifier(i) if i.node.ident == "manifest") =>
                {
                    ensure!(
                        call.replace(&a.rhs).is_none(),
                        "multiple manifest assignments"
                    );
                }
                _ => {}
            }
        }
        let expr = call.context("expected manifest = module(...)")?;
        let Expr::Call(c, args) = &expr.node else {
            bail!("expected manifest = module(...)")
        };
        ensure!(
            matches!(&c.node, Expr::Identifier(i) if i.node.ident == "module")
                && imports.get("module").is_some_and(|s| s == "module"),
            "expected a direct call to Buckmod's module()"
        );
        let mut entries = BTreeMap::new();
        let mut groups = BTreeMap::new();
        for arg in &args.args {
            ensure!(
                !matches!(arg.node, Argument::KwArgs(_) | Argument::Args(_)),
                "cannot edit unpacked module arguments"
            );
            let Argument::Named(k, v) = &arg.node else {
                continue;
            };
            let group = match k.node.as_str() {
                "deps" => "deps",
                "dev_deps" => "dev_deps",
                _ => continue,
            };
            let Expr::Dict(items) = &v.node else {
                bail!("{group} must be a literal dictionary for automatic edits")
            };
            ensure!(
                groups.insert(group, range(v.span)).is_none(),
                "duplicate {group}"
            );
            for (key, val) in items {
                let name = literal(key).context("dependency keys must be literal strings")?;
                let item = Entry {
                    group,
                    pin: pin(name, val, &imports).unwrap_or(Pin::Computed),
                    span: range(key.span.merge(val.span)),
                };
                ensure!(
                    entries.insert(name.into(), item).is_none(),
                    "duplicate dependency {name}"
                );
            }
        }
        Ok(Self {
            src,
            entries,
            groups,
            call: range(expr.span),
            helpers: imports,
            import,
            comments: ast.comments().iter().copied().map(range).collect(),
        })
    }

    pub fn find(&self, key: &str) -> Result<(&str, &Entry)> {
        if let Some((alias, e)) = self.entries.get_key_value(key) {
            return Ok((alias, e));
        }
        let mut hits = self
            .entries
            .iter()
            .filter(|(_, e)| matches!(&e.pin, Pin::Registry{package,..}|Pin::Source{package,..} if package==key));
        let (alias, entry) = hits
            .next()
            .with_context(|| format!("unknown direct dependency {key}"))?;
        ensure!(
            hits.next().is_none(),
            "{key} has multiple aliases, select one"
        );
        Ok((alias, entry))
    }

    // Preserve the project's quote style. Complex string syntax is read-only.
    pub fn replace(&self, span: &Range<usize>, value: &str) -> Result<Edit> {
        let text = &self.src[span.clone()];
        let quote = text.chars().next().context("empty string span")?;
        ensure!(
            matches!(quote, '\'' | '"')
                && text.ends_with(quote)
                && !text[1..text.len() - 1].contains([quote, '\\', '\n', '\r']),
            "edit complex string syntax by hand"
        );
        ensure!(
            !value.contains([quote, '\\', '\n', '\r']),
            "invalid replacement"
        );
        Ok((span.clone(), format!("{quote}{value}{quote}")))
    }

    pub fn add(
        &self,
        group: &str,
        name: &str,
        value: &str,
        helper: Option<&str>,
    ) -> Result<Vec<Edit>> {
        ensure!(
            !self.entries.contains_key(name),
            "{name} already exists, use update"
        );
        let mut edits = vec![];
        if let Some(kind) = helper {
            match self.helpers.get(kind) {
                Some(id) => ensure!(id == kind, "{kind} is already bound to another symbol"),
                None => {
                    let pos = self.import.context("missing Buckmod load")?;
                    edits.push((pos..pos, format!(", \"{kind}\"")));
                }
            }
        }
        let item = format!("\"{name}\": {value}");
        let (scope, item) = match self.groups.get(group) {
            Some(dict) => (dict, item),
            None => (&self.call, format!("{group} = {{{item}}}")),
        };
        let close = scope.end - 1;
        let body = &self.src[scope.clone()];
        ensure!(body.ends_with(['}', ')']), "cannot locate end of {group}");
        let nl = if self.src.contains("\r\n") {
            "\r\n"
        } else {
            "\n"
        };
        let line = self.src[..close].rfind('\n').map_or(0, |i| i + 1);
        let indent = &self.src[line..close];
        let open = scope.start + body.find(['{', '(']).context("missing opening delimiter")? + 1;
        let content = &self.src[open..close];
        // Commas belong before any trailing comments. Mask comments while
        // preserving byte positions, then append the new entry on its own line.
        let mut clean = content.to_owned();
        for span in self
            .comments
            .iter()
            .filter(|r| r.start >= open && r.end <= close)
        {
            clean.replace_range(span.start - open..span.end - open, &" ".repeat(span.len()));
        }
        let last = clean.trim_end();
        let pos = open + last.len();
        let comma = !last.is_empty() && !last.ends_with(',');
        if content.contains('\n') && indent.trim().is_empty() {
            let prefix = content
                .lines()
                .skip(1)
                .find(|l| !l.trim().is_empty())
                .map(|l| l[..l.len() - l.trim_start().len()].to_owned())
                .unwrap_or_else(|| format!("{indent}    "));
            if comma {
                edits.push((pos..pos, ",".into()));
            }
            edits.push((line..line, format!("{prefix}{item},{nl}")));
        } else {
            let sep = if last.is_empty() {
                ""
            } else if comma {
                ", "
            } else {
                " "
            };
            edits.push((pos..pos, format!("{sep}{item}")));
        }
        Ok(edits)
    }

    pub fn remove(&self, entry: &Entry) -> Result<Edit> {
        ensure!(
            !matches!(entry.pin, Pin::Computed),
            "edit computed dependencies by hand"
        );
        let mut r = entry.span.clone();
        let suffix = &self.src[r.end..];
        let gap = suffix.len() - suffix.trim_start_matches([' ', '\t']).len();
        if suffix[gap..].starts_with(',') {
            r.end += gap + 1;
        }
        let line = self.src[..r.start].rfind('\n').map_or(0, |i| i + 1);
        let tail = &self.src[r.end..];
        let rest = tail.trim_start_matches([' ', '\t']);
        if self.src[line..r.start].trim().is_empty() && rest.starts_with(['\r', '\n']) {
            r.start = line;
            r.end += tail.find('\n').context("missing newline")? + 1;
        } else if !rest.starts_with(['#', '\r', '\n']) {
            r.end += tail.len() - rest.len();
        }
        Ok((r, String::new()))
    }
}

pub fn apply(src: &str, mut edits: Vec<Edit>) -> Result<String> {
    let mut text = src.to_owned();
    edits.sort_by_key(|(span, _)| span.start);
    for (r, value) in edits.into_iter().rev() {
        text.replace_range(r, &value);
    }
    Manifest::parse(&text).context("could not produce an editable manifest")?;
    Ok(text)
}

#[cfg(test)]
mod tests {
    use super::*;
    const LOAD: &str = "load(\"@buckmod//:defs.bzl\", \"module\")\n";

    #[test]
    fn preserve_formatting() {
        let src = format!("{LOAD}# 版本\nmanifest = module('app', deps = {{\n    'a': 'org/a@1', # keep\n    'b': 'org/a@1',\n}}, toolchains = choose())\n")
            .replace('\n', "\r\n");
        let m = Manifest::parse(&src).unwrap();
        assert!(m.find("org/a").is_err());
        let Pin::Registry { value, .. } = &m.entries["a"].pin else {
            panic!()
        };
        let result = apply(&src, vec![m.replace(value, "org/a@2").unwrap()]).unwrap();
        assert_eq!(result, src.replacen("org/a@1", "org/a@2", 1));
    }

    #[test]
    fn add_to_commented_module() {
        let src = format!("{LOAD}manifest = module(\n    'app'  # keep\n)\n");
        let m = Manifest::parse(&src).unwrap();
        let s = apply(
            &src,
            m.add("dev_deps", "fmt", "local(\"vendor/fmt\")", Some("local"))
                .unwrap(),
        )
        .unwrap();
        assert!(s.contains("'app',  # keep\n    dev_deps = {\"fmt\": local(\"vendor/fmt\")},\n)"));
        assert!(matches!(
            Manifest::parse(&s).unwrap().entries["fmt"].pin,
            Pin::Source { kind: "local", .. }
        ));
    }

    #[test]
    fn edit_only_literal_entries() {
        let src = format!(
            "{LOAD}manifest = module('app', deps={{'x': choose(), 'y':'1'}},dev_deps={{'tool':'1'}})"
        );
        let m = Manifest::parse(&src).unwrap();
        assert!(m.remove(&m.entries["x"]).is_err());
        let s = apply(
            &src,
            vec![
                m.remove(&m.entries["y"]).unwrap(),
                m.remove(&m.entries["tool"]).unwrap(),
            ],
        )
        .unwrap();
        assert!(s.contains("choose()"));
        assert_eq!(Manifest::parse(&s).unwrap().entries.len(), 1);
        for arg in [
            "deps=f()",
            "deps={name: '1'}",
            "deps={'x':'1'}, dev_deps={'x':'2'}",
            "**args",
        ] {
            assert!(Manifest::parse(&format!("{LOAD}manifest = module('app', {arg})")).is_err());
        }
    }
}
