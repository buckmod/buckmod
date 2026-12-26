"""Provide a test hook to packages that request it."""

def testing(ctx):
    if any(ctx.tags.values()):
        return {"project_tests": "1"}
    return {}
