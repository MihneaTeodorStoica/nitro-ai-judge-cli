# AUR package handoff

The community-maintained [AUR package](https://aur.archlinux.org/packages/nitro-ai-judge-cli)
is at **2.2.1-2**. This handoff is for its maintainer,
[razv](https://aur.archlinux.org/account/razv). The proposed `3.2.0-1`
[PKGBUILD](../packaging/aur/PKGBUILD) and
[.SRCINFO](../packaging/aur/.SRCINFO) point to the future upstream `v3.2.0`
tag. They are not an AUR submission. Use PyPI for the current CLI until the
AUR package is updated.

- The wheel installs `/usr/bin/naij` and the deprecated `/usr/bin/nitro-cli`
  alias. It does not install `naji`.
- Runtime requirements match the wheel: Python `>=3.10`, Textual `>=8.2,<9`,
  and aiohttp `>=3.14.4,<4`.
- The package installs `LICENSE`, `NOTICE`, and both bundled font licenses
  under `/usr/share/licenses/nitro-ai-judge-cli/`. Its SPDX expression is
  `MIT AND OFL-1.1`.
- Podman with Compose is the preferred optional Play runtime. Docker with
  Compose is also supported. Neither is required for ordinary CLI use.

## Validate an untagged candidate

In a disposable Arch VM with `devtools`, start in the checkout at the exact
candidate commit. Check the release recipe's generated metadata first, then
replace only the source line in a temporary copy. This needs no public tag.

```sh
checkout=$(git rev-parse --show-toplevel)
candidate=$(git -C "$checkout" rev-parse HEAD)
scratch=$(mktemp -d /tmp/naij-aur.XXXXXX)
mkdir "$scratch/recipe"
git -C "$checkout" show "$candidate:packaging/aur/PKGBUILD" > "$scratch/recipe/PKGBUILD"
git -C "$checkout" show "$candidate:packaging/aur/.SRCINFO" > "$scratch/recipe/.SRCINFO"
cd "$scratch/recipe"
makepkg --printsrcinfo > .SRCINFO.generated
diff -u .SRCINFO .SRCINFO.generated
```

Continue only if the diff is empty. Fetch the candidate into a local bare
repository outside the temporary recipe, and bind it read-only into the build
chroot:

```sh
git init --bare "$scratch/candidate.git"
git -C "$scratch/candidate.git" fetch "$checkout" "$candidate:refs/heads/candidate"
git -C "$scratch/candidate.git" symbolic-ref HEAD refs/heads/candidate
sed -i "/^source=/c\\source=(\"nitro-ai-judge-cli::git+file://$scratch/candidate.git#commit=$candidate\")" PKGBUILD
extra-x86_64-build -r "$scratch/chroots" -- -D "$scratch/candidate.git"
```

If stable Arch does not yet have `python-aiohttp>=3.14.4`, record that as a
stable-build blocker. [Extra Testing](https://archlinux.org/packages/extra-testing/x86_64/python-aiohttp/)
can provide a separate validation with `extra-testing-x86_64-build` in an
isolated testing VM. Do not lower the dependency or mix testing packages into
a stable host.

Install the resulting package in a clean disposable VM with the same
repositories as the build:

```sh
sudo pacman -U ./nitro-ai-judge-cli-3.2.0-1-any.pkg.tar.zst
pacman -Ql nitro-ai-judge-cli
naij --help
nitro-cli --help
! command -v naji
NAIJ_STATE_DIR="$(mktemp -d)" naij tui
```

Check the installed fonts and license files, the alias warning, and that the
TUI starts and exits in a terminal. Test Play separately with a supported
runtime. Keep the temporary source override and package private.

## After the upstream tag exists

Build again from the unmodified recipe, using the official `v3.2.0` tag.
Regenerate `.SRCINFO` with `makepkg --printsrcinfo`, compare it to the checked-in
metadata, and verify the resulting package on stable Arch before publishing.
Do not use the temporary source override for an AUR update. The `SKIP`
checksum is conventional for a Git source; it does not replace checking the
tag against the reviewed release commit.
