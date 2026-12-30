set -eu
umask 077
unset BOARD_BIND
task=$1
backend=${BACKEND:-auto}
if [ "$backend" = auto ]; then
    if command -v podman >/dev/null; then backend=podman; else backend=uv; fi
fi
version=3.12
profile=dev
if [ "$backend" = uv ]; then
    command -v uv >/dev/null || { echo 'Install rootless Podman or uv.' >&2; exit 1; }
    test ! -L .venv-dev || exit 1
    export UV_PROJECT_ENVIRONMENT=".venv-dev/tasks-$version"
    set -- --locked --python "$version" --group board --group checks
    case "$task" in
        bootstrap) exec uv sync "$@" ;;
        clean)
            for dir in .venv-dev/tasks-3.9 .venv-dev/tasks-3.12; do
                if [ -f "$dir/pyvenv.cfg" ]; then rm -rf -- "$dir"; fi
            done
            exit 0 ;;
    esac
    exec uv run "$@" poe "$task"
fi

[ "$backend" = podman ] || { echo 'Select podman or uv.' >&2; exit 1; }
[ "$(podman --remote=false info --format '{{.Host.Security.Rootless}}')" = true ] ||
    { echo 'Start rootless Podman.' >&2; exit 1; }
if [ "$task" = clean ]; then
    exec podman --remote=false image rm --ignore localhost/cheyenne-dev:3.12 localhost/cheyenne-dev:3.9 \
        localhost/cheyenne-browser:3.12 localhost/cheyenne-desktop:3.12 \
        localhost/cheyenne-maps:3.12 localhost/cheyenne-deploy:3.12
fi
set -- --build-arg "PROFILE=$profile"
image=$(podman --remote=false build --quiet --layers --pull=missing "$@" --tag "localhost/cheyenne-$profile:$version" .)
if [ "$task" = bootstrap ]; then exit 0; fi

set -- --rm --pull=never --read-only --userns=keep-id --cap-drop=ALL --security-opt=no-new-privileges
case "$task" in
    dev)
        set -- "$@" --publish 127.0.0.1:8642:8642 --env BOARD_BIND=0.0.0.0 \
            --volume cheyenne-board-data:/work/data --volume cheyenne-board-cache:/work/.cache ;;
esac
exec podman --remote=false run "$@" "$image" "$task"
