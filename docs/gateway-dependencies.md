# Optional gateway dependency lock

Keep the Playground and runtime core independent of the gateway environment. For serving, use an empty virtual environment with standard CPython 3.11–3.14 on glibc Linux x86-64 or ARM64. Run from the repository root.

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-gateway.lock
python -m pip check
```

[The lock](../requirements-gateway.lock) pins three direct and fourteen transitive distributions. It allows sixteen universal wheels and eight pydantic-core wheels for the listed architectures and Python ABIs. Builds from source, free-threaded interpreters and other platform targets are outside this lock. Use a fresh environment because pip can reuse already installed packages without verifying their hashes.

[Version pins](../requirements-gateway.txt) match the lock and can be included in tests/requirements.txt without enabling hash mode on unrelated test tooling. CI installs the verified gateway wheels first. The development test dependency tree is not fully hash-locked. For a standalone notebook, make the lock available alongside the notebook before installing into a dedicated serving environment. An inline install of the three direct dependencies alone does not reproduce this environment.

## Verification on 16 December 2026

- Checked SHA-256 values against the PyPI release metadata for all 24 downloaded wheels. A changed hash in a disposable lock caused pip to refuse the download.
- Resolved from that local wheel set with pip download, hash checking and binary-only mode for both architectures and all four CPython ABIs. These are resolution checks only for ARM64 and Python 3.11.
- On x86-64 the nine gateway fixture tests at baseline 6387ff6 passed with fresh installations on 3.12.3, 3.13.8 and 3.14.2. The 3.12 check used an isolated target and disabled site imports. The other two used fresh virtual environments and passed pip check. Added test dependencies in the 3.13 environment and repeated pip check successfully.
- The PyPI release JSON returned no active advisory entries for these 17 versions at the time checked. This is a point-in-time metadata check. It cannot establish provenance, detect undisclosed issues or cover the underlying interpreter, operating system or test-only packages.

## Updating

Resolve in an isolated environment. Check the license, Requires-Python, dependency markers, yanked status and advisories of each changed distribution. Record exact versions in both files. Include only reviewed wheel hashes from each release, recheck downloaded files and run the clean-install matrix again. Keep the application and CI Python targets aligned. Run the manifest parity test and full suite before accepting the update.
