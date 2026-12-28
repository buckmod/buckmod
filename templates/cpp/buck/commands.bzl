"""Workspace commands enabled by direct dependency aliases and toolchain roles."""

COMMANDS = {
    "cxx_rules": {
        "cpp.explain": "explain.bxl:explain",
    },
    "cpp_devtools": {
        "cpp.check": "check.bxl:all",
        "cpp.ci": "check.bxl:ci",
        "cpp.compdb": "ide.bxl:compdb",
        "cpp.fmt": "check.bxl:fmt",
        "cpp.impact": "ide.bxl:impact",
        "cpp.lint": "check.bxl:lint",
        "cpp.prepare": "ide.bxl:prepare",
        "cpp.syntax": "syntax.bxl:check",
    },
}
