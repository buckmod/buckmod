_X86 = "x86_64-unknown-linux-gnu"
_ARM = "aarch64-unknown-linux-gnu"
_EL8 = "el8@2026.12.1-1"

SDK = dict(
    compiler = "clang@23.1.8-1",
    host = _X86,
    runtime = "libcxx@23.1.8-1",
    targets = {
        "host": struct(triple = _X86, sysroot = "el7@2026.12.1-1"),
        "newer": struct(triple = _X86, sysroot = _EL8, linkage = "shared"),
        "custom": struct(triple = _X86, sysroot = _EL8, source = True),
        "arm": struct(triple = _ARM, sysroot = _EL8),
        "musl": struct(triple = "x86_64-unknown-linux-musl", sysroot = "musl@2026.12.1-1"),
        "arm_musl": struct(triple = "aarch64-unknown-linux-musl", sysroot = "musl@2026.12.1-1"),
    },
)
