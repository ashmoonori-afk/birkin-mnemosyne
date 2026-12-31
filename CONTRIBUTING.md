# Contributing

Thanks for helping birkin-mnemosyne.

## Before a change

Opening an issue before implementation is useful for a new behavior or a change
to an existing contract: write semantics, MCP tool schemas, INDEX routing, or
the Hermes provider. Small fixes and tests can go straight to a pull request.

The core must keep using only the Python standard library. Optional
dependencies belong to an existing extra (`mcp`, `semantic`, `bench`, `dev`).
Never include a personal vault, a secret, or a machine-specific path in a
change, test, or fixture.

## Development

```bash
python -m pip install -e ".[dev,mcp,semantic]"
python -m pytest -q
python -m ruff check .
```

The MCP, semantic and static-model suites skip when their extras are not
installed. The full suite takes several minutes; run the focused test files
while iterating. On Windows, symlink fixtures can fail with `WinError 1314`
when the account lacks the symlink privilege; run those tests where symlink
creation is allowed.

## Invariants to preserve

- Notes are the durable store: Markdown files a user can read, grep, and diff.
  The search cache is rebuildable.
- Forget, review and curation archive through the checked journal; they never
  delete notes. Preview is the default and the safety gate stays in the core.
- Supersession is additive frontmatter state (`superseded_by` holds the
  replacement's vault-relative POSIX path, `superseded_at` a UTC timestamp),
  never deletion or automatic archiving. Applied supersedes journal both exact
  note images in one review transaction and are byte-exact reversible; legacy
  text-only markers are not state. Ordinary recall excludes superseded notes
  by default without rescoring remaining hits; complete INDEX and handoff
  bundles stay untouched. Plan references freeze to notes' vault-relative
  paths at plan start (an ambiguous bare stem cannot be retargeted by an
  earlier link/rezone), and paths with control characters or line breaks are
  never written into frontmatter.
- INDEX routing is additive and idempotent. Writes do not remove routes or
  automatically reroute a note, and complete startup reads are never silently
  truncated.
- Recall output is stored data written by earlier sessions. It is not an
  instruction to the agent.
- A behavior that changes ranking, context cost, write semantics, or safety
  needs a test and, where the repository measures it, a before/after result.

## Documentation

`README.md` and `README.ko.md` are kept in parity. Update both, plus
`integrations/hermes/README.md` for provider behavior and the `CHANGELOG.md`
Unreleased section for user-visible changes. Keep links absolute when they must
work from PyPI.

## License

By contributing, you agree that your contribution is licensed under the MIT
License (see `LICENSE` and `NOTICE`).
