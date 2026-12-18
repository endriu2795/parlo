# Release Guide (Maintainers)

The [Release workflow](../.github/workflows/release.yml) runs when a stable tag such as `v0.3.32` is pushed to [endriu2795/parlo](https://github.com/endriu2795/parlo). Git can use SSH for both pushes. GitHub Actions provides a temporary token for publishing. For custom fork installers, see [CONTRIBUTING.md](../CONTRIBUTING.md#installers-and-forks).

## One-time setup

1. In GitHub **Settings → Environments**, create the environment `release`. Restrict deployments to selected tags matching `v*`.
2. Add the environment secret `TAURI_SIGNING_PRIVATE_KEY` with the full contents of the existing Tauri updater key (`.tools/updater/presentio.key` or `.tools/updater/parlo.key`). It must match the public key in `scripts/official-updater.json`. Keep the SSH key on your computer.
3. If the Tauri key has a password, add `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`. Omit this secret for an empty password.

## Publish Windows x64

Before publishing binaries, verify all items in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Prepare the version, commit the changes and push to `main`.

```sh
npm run release:version -- <VERSION>
git add package.json package-lock.json src-tauri/tauri.conf.json src-tauri/Cargo.toml src-tauri/Cargo.lock
git commit -m "Release <VERSION>"
git push origin main
```

Once CI passes, create and push the version tag from a clean checkout matching `origin/main`.

```sh
npm run release
```

The equivalent manual commands are `git tag v<VERSION>` and `git push origin refs/tags/v<VERSION>`. Use either method once.

The Windows runner builds the Vulkan runtime and NSIS installer. A separate job signs the update, verifies the signature against the official public key, and publishes the installer, signature, platform metadata and `latest.json`. Windows Authenticode signing is separate.

If a job fails, fix the configuration and select **Re-run failed jobs** in Actions. For a source change, commit a new version and push its tag. Published binaries are never replaced.

## Optional macOS packages

The Mac maintainer can add packages from the **same commit** using the existing local signing key and an authenticated GitHub CLI.

```sh
bash scripts/pubblica-mac.command
```
