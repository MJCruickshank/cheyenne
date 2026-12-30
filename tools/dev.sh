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
case "$task" in
    test39) version=3.9; task=test ;;
    test312) task=test ;;
    browser|desktop) profile=$task ;;
    world) profile=maps; task=world-live ;;
    world-offline|world-reset) profile=maps ;;
    prepare-map|collect|regional|static)
        profile=maps
        export REGION=${REGION:-jamaica}
        case "$REGION" in
            [!a-z0-9]*|*[!a-z0-9_-]*) echo 'Use a region ID.' >&2; exit 1 ;;
        esac ;;
    deploy)
        : "${HOST:?Set HOST to the SSH host.}" "${DEST:?Set DEST to the target directory.}"
        profile=deploy ;;
esac

case "$task" in
    prepare-map|collect|regional|static) dirs='.cache .cache/sitrep data data/sitrep dist dist/world' ;;
    accounts|serve) dirs='private private/reader dist dist/world' ;;
    deploy) dirs='private private/transfer dist dist/world' ;;
    package) dirs='dist dist/python' ;;
    desktop) dirs='desktop desktop/dist' ;;
    *) dirs='' ;;
esac
for dir in $dirs; do
    if [ -L "$dir" ]; then echo "Use a local directory for $dir." >&2; exit 1; fi
done

if [ "$backend" = uv ]; then
    command -v uv >/dev/null || { echo 'Install rootless Podman or uv.' >&2; exit 1; }
    test ! -L .venv-dev || exit 1
    export UV_PROJECT_ENVIRONMENT=".venv-dev/tasks-$version"
    set -- --locked --python "$version" --group board --group checks
    case "$profile" in
        browser|desktop|maps) set -- "$@" --group "$profile" ;;
    esac
    case "$task" in
        bootstrap) exec uv sync "$@" ;;
        browser) uv run "$@" python -m playwright install chromium --only-shell ;;
        accounts) mkdir -p private/reader ;;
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
if [ "$version" = 3.9 ]; then
    set -- "$@" --build-arg PYTHON_IMAGE=docker.io/library/python:3.9-slim-bookworm@sha256:a02e9c5406c416c504d6c9a1a306ff4080c3173f1008d192f953bd20382a2d5c
fi
image=$(podman --remote=false build --quiet --layers --pull=missing "$@" --tag "localhost/cheyenne-$profile:$version" .)
if [ "$task" = bootstrap ]; then exit 0; fi

set -- --rm --pull=never --read-only --userns=keep-id --cap-drop=ALL --security-opt=no-new-privileges
case "$task" in
    package)
        mkdir -p dist/python
        files=$(git ls-files -- '*.py' web viewer regions LICENSE pyproject.toml)
        set -- "$@" --network=none --env SOURCE_DATE_EPOCH --env "CHEYENNE_PACKAGE_FILES=$files" \
            --volume "$PWD/dist/python:/work/dist/python:Z" ;;
    test|desktop-test)
        set -- "$@" --network=none --tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=768m ;;
    browser)
        set -- "$@" --shm-size=512m ;;
    desktop)
        mkdir -p desktop/dist
        epoch=${SOURCE_DATE_EPOCH-$(git log -1 --format=%ct)}
        exec podman --remote=false run "$@" --tmpfs /tmp:rw,exec,nosuid,nodev,mode=1777,size=6g \
            --env "SOURCE_DATE_EPOCH=$epoch" --volume "$PWD/desktop/dist:/out:Z" --entrypoint sh "$image" -ec '
                cp -R /work /tmp/build
                cd /tmp/build
                uv run --offline --no-sync poe desktop
                cp -R desktop/dist/. /out/' ;;
    dev)
        set -- "$@" --publish 127.0.0.1:8642:8642 --env BOARD_BIND=0.0.0.0 \
            --volume cheyenne-board-data:/work/data --volume cheyenne-board-cache:/work/.cache ;;
    world-live|world-offline|world-reset)
        if [ -t 1 ]; then set -- "$@" --tty; fi
        set -- "$@" --log-driver=none --publish 127.0.0.1:9443:9443 --env BOARD_BIND=0.0.0.0 \
            --env XDG_STATE_HOME=/state --volume cheyenne-world-state:/state:U \
            --env XDG_CACHE_HOME=/cache --volume cheyenne-world-cache:/cache:U ;;
    prepare-map|collect|regional|static)
        mkdir -p .cache/sitrep
        set -- "$@" --env REGION --volume "$PWD/.cache/sitrep:/work/.cache/sitrep:Z"
        if [ "$task" != collect ]; then set -- "$@" --network=none; fi
        if [ "$task" != prepare-map ]; then
            mkdir -p data/sitrep
            set -- "$@" --volume "$PWD/data/sitrep:/work/data/sitrep:Z"
        fi
        if [ "$task" = regional ] || [ "$task" = static ]; then
            mkdir -p dist/world
            set -- "$@" --env SOURCE_DATE_EPOCH --volume "$PWD/dist/world:/work/dist/world:Z"
        fi ;;
    accounts)
        mkdir -p private/reader
        set -- "$@" --network=none --volume "$PWD/private/reader:/work/private/reader:Z" ;;
    serve)
        set -- "$@" --publish 127.0.0.1:8443:8443 --env BOARD_BIND=0.0.0.0 \
            --volume "$PWD/dist/world:/work/dist/world:ro,Z" --volume "$PWD/private/reader:/work/private/reader:ro,Z" ;;
    deploy)
        set -- "$@" --env HOST --env DEST --volume "$PWD/dist/world:/work/dist/world:ro,Z"
        for name in id_ed25519 known_hosts; do
            file="private/transfer/$name"
            test -f "$file" && test ! -L "$file" || { echo "Supply $file." >&2; exit 1; }
            set -- "$@" --volume "$PWD/$file:/work/$file:ro,Z"
        done ;;
esac
exec podman --remote=false run "$@" "$image" "$task"
