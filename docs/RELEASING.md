# Releasing

Releases are published to PyPI by GitHub Actions when a version tag is pushed. No API tokens are
stored anywhere: PyPI trusts this repository's workflow directly ("trusted publishing").

## One-time setup

1. On PyPI, open **Your account → Publishing → Add a new pending publisher** and enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `hearthglyph` |
   | Owner | `EthicSyber` |
   | Repository name | `hearthglyph` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

2. On GitHub, open **Settings → Environments → New environment** and name it `pypi`.
   Optionally add yourself as a required reviewer, so every release waits for your approval.

The first successful release creates the project on PyPI and turns the pending publisher into a
normal one.

## Each release

1. Make sure `main` is green in CI.
2. Set the version in **both** `pyproject.toml` and `hearthglyph/__init__.py`. A test fails if they differ.
3. Add a section for it at the top of [CHANGELOG.md](../CHANGELOG.md).
4. Regenerate the docs (`python scripts/make_reference.py`) and, if something visible changed,
   the screenshots (`python scripts/make_screenshots.py`).
5. Commit, then tag and push:

   ```sh
   git commit -am "Release 0.1.1"
   git tag v0.1.1
   git push origin main v0.1.1
   ```

The **release** workflow then:

1. checks the tag matches the package version (`v0.1.1` ↔ `0.1.1`)
2. runs the tests
3. builds the sdist and wheel and runs `twine check`
4. publishes to PyPI
5. creates a GitHub release with the built files attached

If something fails, fix it, delete the tag (`git tag -d v0.1.1 && git push origin :v0.1.1`) and
tag again. PyPI never accepts the same version twice, so if the publish step itself succeeded,
bump the version instead.

## Versioning

hearthglyph follows [semantic versioning](https://semver.org). While the version is `0.x`, minor
versions may change the API; the changelog lists any breaking changes under **Changed**.

## Building locally

```sh
pip install build twine
python -m build
twine check --strict dist/*
```

The README on PyPI has its relative links and images rewritten to absolute GitHub URLs at build
time (by `hatch-fancy-pypi-readme`), so they work there too.
