"""Registry checks shared with module resolution."""

load("//internal:validate.bzl", _bind = "bind_imports", _deps = "check_deps", _entry = "check_entry")

check_deps = _deps
check_entry = _entry
bind_imports = _bind
