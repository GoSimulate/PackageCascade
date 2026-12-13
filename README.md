# PackageCascade

[![CI](https://img.shields.io/github/actions/workflow/status/GoSimulate/PackageCascade/ci.yml?branch=main&style=for-the-badge&logo=github&label=CI)](https://github.com/GoSimulate/PackageCascade/actions/workflows/ci.yml)
[![CD](https://img.shields.io/github/actions/workflow/status/GoSimulate/PackageCascade/cd.yml?branch=main&style=for-the-badge&logo=github&label=CD)](https://github.com/GoSimulate/PackageCascade/actions/workflows/cd.yml)
[![NuGet](https://img.shields.io/nuget/v/PackageCascade?style=for-the-badge&logo=nuget)](https://www.nuget.org/packages/PackageCascade/)
[![NuGet Downloads](https://img.shields.io/nuget/dt/PackageCascade?style=for-the-badge)](https://www.nuget.org/packages/PackageCascade/)
[![License](https://img.shields.io/github/license/GoSimulate/PackageCascade?style=for-the-badge)](LICENSE)

PackageCascade plans and builds releases for .NET solutions whose packages have independent versions. When a dependency changes, it includes the packages that depend on it, so you can release a consistent set without giving every package the same version.

> [!WARNING]
> We developed this library for our own internal use and are sharing it because we believe it may be useful to the wider developer community. Issues and pull requests are welcome, but we make no support commitments or warranties, and we cannot guarantee that we will respond to issues or review or merge pull requests.

## Release workflow

Use `plan` to inspect what needs releasing, then either execute the JSON plan yourself or pass it to `apply`. Planning is read-only. Applying builds and packs the selected projects in dependency order, verifies the package identities and inter-package dependency versions, and creates local Git tags.

Your pipeline owns tests, package publication, pushing tags, and any recovery or rollback. Run plan and apply against the same checkout without changing it between steps: apply builds the current files and tags the current `HEAD`.

### Run the CLI

[GitHub releases](https://github.com/GoSimulate/PackageCascade/releases) containing these actions include a self-contained CLI for Linux x64, Windows x64, macOS x64, and macOS arm64. Download the binary for your runner; the tool itself does not require a .NET runtime. Planning and applying still require the SDK used by the consumer projects.

From the repository you want to release, point `cli` at the downloaded binary. These examples use Bash:

```sh
cli=/absolute/path/to/PackageCascade-linux-x64
chmod +x "$cli"

"$cli" plan src/Example.slnx --outfile release-plan.json
# Inspect release-plan.json before applying it.
"$cli" apply --infile release-plan.json --output artifacts/packages
```

For a single pipeline step, the plan can be streamed directly:

```sh
set -o pipefail
"$cli" plan src/Example.slnx |
  "$cli" apply --output artifacts/packages
```

### Use the GitHub Actions

The `plan` and `apply` composite actions download a specified PackageCascade release and expose paths to their JSON results. This example is a workflow in the repository being released. Replace `<release-tag>` with a published PackageCascade tag, and use that same tag in each `uses` reference and `version` input. Change the solution path to match your repository.

```yaml
name: Prepare packages
on: workflow_dispatch
jobs:
  prepare:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7.0.1
        with:
          fetch-depth: 0
      - uses: actions/setup-dotnet@v6.0.0
        with:
          global-json-file: global.json
      - id: plan
        uses: GoSimulate/PackageCascade/.github/actions/plan@<release-tag>
        with:
          version: <release-tag>
          solution: src/Example.slnx
      - id: apply
        if: steps.plan.outputs.has-packages == 'true'
        uses: GoSimulate/PackageCascade/.github/actions/apply@<release-tag>
        with:
          version: <release-tag>
          plan-path: ${{ steps.plan.outputs.plan-path }}
          output-directory: artifacts/packages
```

The plan action exposes `plan-path` and `has-packages`. The latter is the string
`true` when the plan selects packages, or `false` when no release is needed.
Use it to gate apply, publication, and tag pushes. The plan action requires jq.

The example reads the SDK version from the consumer repository's `global.json`; configure SDK installation for your repository if it uses another method. Run your own tests before applying the plan. The apply action exposes `result-path` for subsequent publication or tag-push steps. Both actions accept an optional `repository` path; plan also accepts `configuration`, while apply accepts `include-symbols`.

### Publish packages and push tags

The `publish` action sends the `.nupkg` files recorded in an apply result to
each selected feed, including accompanying symbol packages through NuGet's
symbol publishing support where the feed supports it. Use `include-symbols: true` on `apply` to generate
them. The caller
installs the .NET SDK and provides feed authentication, including any trusted
publishing login. Each feed has a `source` URL or configured NuGet source name
and an optional `api-key`. NuGet configuration and credential providers remain
available when an API key is not needed.

Append these steps after `apply`. Use a PackageCascade revision containing the
new actions; these examples track `main`:

```yaml
- uses: GoSimulate/PackageCascade/.github/actions/publish@main
  if: steps.plan.outputs.has-packages == 'true'
  with:
    result-path: ${{ steps.apply.outputs.result-path }}
    feeds: |
      - source: https://api.nuget.org/v3/index.json
        api-key: ${{ secrets.NUGET_API_KEY }}
      - source: https://nuget.pkg.github.com/${{ github.repository_owner }}/index.json
        api-key: ${{ github.token }}
- uses: GoSimulate/PackageCascade/.github/actions/push-tags@main
  if: steps.plan.outputs.has-packages == 'true'
  with:
    result-path: ${{ steps.apply.outputs.result-path }}
```

For this example, grant the job `contents: write` and `packages: write`, and
retain checkout credentials so Git can push the tags. Both actions use
`astral-sh/setup-uv` and run their helper scripts through uv.

| Action | Input | Default | Meaning |
| --- | --- | --- | --- |
| `publish` | `result-path` | Required | Apply result JSON file. |
| `publish` | `feeds` | Required | Non-empty YAML list of `source` and optional `api-key` entries. |
| `publish` | `sign-command` | Empty | Optional YAML argument list for an in-place package signer. |
| `publish` | `skip-duplicate` | `'true'` | Treat NuGet HTTP 409 responses as already published versions. |
| `publish` | `FailOnNothingToPublish` | `'false'` | Fail when the apply result has an empty package list. |
| `push-tags` | `result-path` | Required | Apply result JSON file. |
| `push-tags` | `repository` | `.` | Local Git repository containing the tags created by apply. |
| `push-tags` | `remote` | `origin` | Destination Git remote. |

Neither action has outputs. Empty package and tag lists succeed without
publishing or pushing anything. Set `FailOnNothingToPublish: 'true'` on `publish`
to fail when there are no packages. Missing or malformed lists still fail.

Signing is disabled when `sign-command` is omitted or empty. To enable it,
install and authenticate your signing tool before calling `publish`, then
supply its executable and arguments as a YAML list:

```yaml
    sign-command: |
      - uv
      - run
      - --script
      - .github/sign-package.py
```

The action appends one absolute `.nupkg` path to the command for each package
in the apply result. The command runs without a shell and must sign that file
in place. It inherits the publishing process's working directory and
environment. Command arguments are literal; shell expansion and pipelines
are not supported. Keep credentials in environment variables where the signer
supports them.

After each signing command succeeds, the action runs
`dotnet nuget verify <package> --all`. Every package must pass signing and
verification before any feed receives an upload. A signing or verification
failure stops publication.
Symbol packages are not passed to the signing command. The signing tool
controls whether files inside each package are also signed. Choose a runner
supported by your signer; enabling the hook does not create a separate job.

Every retry invokes the signer again for all selected packages, including
packages already signed during a previous attempt. Configure the signer to
accept already-signed files, for example by verifying and retaining their
signatures or replacing them. Otherwise, restore fresh unsigned packages
before retrying. `skip-duplicate` applies to uploads and does not skip signing.

Publication stops on the first failed upload;
packages already uploaded remain on their feeds. Existing versions are skipped
by default so publication can be retried with the same apply result. Set
`skip-duplicate: 'false'` to fail on duplicate versions. This uses
[`dotnet nuget push`](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-nuget-push).

The tag action pushes only `CreatedTags` from the result, in one atomic Git
push. Call it after all publication steps succeed. It does not force-update
existing remote tags. The remote must support atomic pushes.

### Build the CLI from source

To build the CLI from source instead, install the SDK specified in this repository's `global.json` and run `dotnet build src/PackageCascade.Cli/PackageCascade.Cli.csproj -c Release`.

Both commands default to the current directory as the Git repository; use `--repository` to select another. Planning defaults to `Release`; `plan --configuration Debug` or a custom configuration records that choice for apply. Add `apply --include-symbols` to generate `.snupkg` files. Apply writes JSON containing the output package paths and created tag names to standard output.

The SDK needed to build PackageCascade does not dictate the target frameworks of your packages. Apply uses the consumer solution's SDK selection and project settings. Versions are supplied during the build, without editing your project files; a reference to another package keeps that package's own version.

## How versions are chosen

Each package has its own release history, tracked by tags named `<PackageId>-v<version>`, such as `Example.Core-v2.3.1`. The planner uses the highest version tag reachable from `HEAD` for that package and examines commits since that tag. In CI, fetch the history and tags needed for those baselines; a shallow checkout with missing tags can make a previously released package appear new.

- A package with no matching reachable tag is included at `0.1.0`.
- `fix:` and `perf:` changes require a Patch bump; `feat:` requires Minor. A conventional commit with `!` or a `BREAKING CHANGE:` footer requires Major.
- Changes are attributed by project directory. When several commits affect a package, the strongest bump wins.
- If B changes and A depends on B, A gets at least a Patch bump, propagating through its dependants. A's own Minor or Major change takes precedence.
- A change to `Directory.Build.props`, `Directory.Build.targets`, `Directory.Packages.props`, or `NuGet.Config` beside the solution file affects every package, with Patch as the minimum even for `build:` or `chore:` commits. A change to the `global.json` selected from the solution directory, or the addition or removal of a nearer one, also affects every package. Other configuration files retain ordinary directory-based handling.

For example, a feature in B can release B from `1.4.0` to `1.5.0` and its unchanged dependant A from `3.2.0` to `3.2.1`. A's package then refers to B at `1.5.0`, rather than inheriting A's version.

## Applying in CI

Apply verifies the generated archives before copying them to the requested output directory and creating tags. It does not run your tests, publish to a feed, or push to a remote. Use the result to drive those subsequent pipeline steps.

Apply stops on failure and does not undo completed steps. A failure during tagging can leave verified archives and some newly created local tags. Your pipeline decides whether to discard the checkout or clean up before retrying; existing tags cause tag creation to fail. Matching archive filenames in the output directory are overwritten, so a dedicated output directory per run makes it easier to identify that run's artefacts.

## Work locally

Install the SDK version in `global.json`, then run:

```sh
dotnet test --solution src/PackageCascade.slnx -c Release
```

The test suite covers planning and execution, public dependency injection, and the built CLI, including plan-to-apply flows through files and a pipe. Repository fixtures are created in temporary directories; tests do not publish packages or push tags.
