# Packaging and releases

Foyer is packaged as `foyer_<version>_all.deb` with the Software-Defined Home Theatre's shared
[packaging kit](https://github.com/praveenchandrahas/Software-Defined-Home-Theatre/tree/main/packaging/kit), like its
sibling projects. The release process is the umbrella's
[release process](https://github.com/praveenchandrahas/Software-Defined-Home-Theatre/blob/main/docs/release-process.md).

## What the package holds

Defined in `packaging/deb.sh`, which the kit's `build-deb.sh` sources:

| Path | What |
|---|---|
| `/usr/lib/foyer/foyer`, `foyer_lib/`, `web/` | The program |
| `/usr/lib/foyer/tools/{faces,scenesearch,render}/` | The helpers' install scripts and programs (they install into the user's home only when run) |
| `/usr/bin/foyer` | A link to the program |
| `/usr/share/doc/foyer/examples/` | `foyer.ini.example`, `scenebook.example.json` |
| `/usr/share/man/man1/foyer.1.gz` | The manual page |

Depends on `python3 (>= 3.10)` and `ffmpeg`; recommends `mpv` and `poppler-utils`; suggests the sibling projects and
rclone. **The package starts nothing and writes nothing into a home folder.** `foyer service` is the user's choice.

`foyer_lib/config.py`'s `tool(rel)` finds a helper's install script wherever Foyer is installed, so messages print a
path that works from a checkout and from the package.

## Build it locally

```bash
git clone https://github.com/praveenchandrahas/Software-Defined-Home-Theatre ../Software-Defined-Home-Theatre
bash ../Software-Defined-Home-Theatre/packaging/kit/build-deb.sh --repo . --out dist   # dist/foyer_<VERSION>_all.deb
```

The build is reproducible: file times are clamped to the last commit's time, owners are root, lists are sorted.

The kit's hooks in this repo: `scripts/ci-test.sh` (the unit tests) and `scripts/ci-smoke.sh` (a throwaway home, a
generated three-second film, then scan, serve, pages, the write guard, the Host check, and loopback-only listening;
`FOYER_SMOKE_BIN=/usr/bin/foyer` points it at an installed package).

## Cut a release

1. Set `VERSION` and add a `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md`. Say plainly what is untested.
2. Merge that through a pull request, with CI green.
3. Optionally run the whole release without publishing: `gh workflow run release --ref main -f dry_run=true`.
4. Tag `main` and push the tag:

    ```bash
    git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z
    ```

`release.yml` then checks that the tag, `VERSION` and the changelog agree, runs CI, builds the package **twice and
compares** (reproducible), writes `SHA256SUMS` and a source tarball, attests provenance, publishes a **pre-release**,
and installs the published `.deb` in a clean `ubuntu:24.04` to smoke-test it.

The workflow never publishes a release as *latest*. Promoting a pre-release is a manual step, taken by the author
after using it.

## Check a release

```bash
gh release download vX.Y.Z -R praveenchandrahas/foyer -p 'foyer_*_all.deb' -p SHA256SUMS
sha256sum -c SHA256SUMS --ignore-missing
gh attestation verify foyer_X.Y.Z_all.deb -R praveenchandrahas/foyer
```
