set -eu
if [ "${1:-}" = docker ]; then
    set -- docker
else
    set -- podman --remote=false
    [ "$("$@" info --format '{{.Host.Security.Rootless}}')" = true ] || exit 1
fi
git archive HEAD | "$@" run --rm -i --security-opt=no-new-privileges \
    --tmpfs /work:rw,nosuid,nodev,size=128m --workdir /work --entrypoint /bin/sh \
    --env 'NIX_CONFIG=experimental-features = nix-command flakes
sandbox = false
build-users-group =' \
    docker.io/nixos/nix@sha256:0d27df6117ca4a3d8cf24ff931746dcaa0f3a3f1da7daab07e5599df34b30a6a \
    -ec 'tar -xf -
         nix flake check --no-update-lock-file --no-build --all-systems
         nix build --no-update-lock-file --no-link . .#world .#publish .#podman
         nix build --no-update-lock-file --no-link --rebuild . .#world .#publish .#podman
         nix run --offline .#world -- --help'
