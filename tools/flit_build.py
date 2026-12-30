import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from flit_core import buildapi


def _build(builder, output, *args):
    root = Path.cwd()
    os.environ.setdefault('SOURCE_DATE_EPOCH', '315532800')
    if not (root / '.git').exists() and (root / 'PKG-INFO').is_file() and (root / 'cheyenne/__init__.py').is_file():
        return builder(output, *args)
    files = os.environ.get('CHEYENNE_PACKAGE_FILES')
    if files is None or (root / '.git').exists():
        files = subprocess.check_output(['git', 'ls-files'], text=True)
    with TemporaryDirectory() as work:
        stage = Path(work)
        package = stage / 'cheyenne'
        for name in files.splitlines():
            path = Path(name)
            if not path.parts or path.anchor or '..' in path.parts:
                raise ValueError('Check the package file list.')
            if any(part.startswith('.') or part in ('private', 'node_modules') for part in path.parts):
                continue
            if name in ('LICENSE', 'pyproject.toml', 'tools/flit_build.py'):
                target = stage / path
            elif name == 'tools/cheyenne_cli.py':
                target = package / '__init__.py'
            elif (path.parent == Path('.') and path.suffix == '.py' or
                  path.parts[0] in ('web', 'viewer') and path.suffix in ('.css', '.html', '.js', '.woff2') or
                  name == 'web/catalog.json' or
                  path.parent == Path('web/vendor/licenses') and path.suffix == '.txt' or
                  path.parent == Path('regions') and path.suffix == '.json' or
                  path.parent in (Path('sitrep'), Path('tools')) and path.suffix == '.py'):
                target = package / path
            else:
                continue
            if (root / path).resolve() != root / path or not path.is_file():
                raise ValueError('Use regular files for the package.')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        (package / 'tools/__init__.py').touch()
        output = str(Path(output).resolve())
        os.chdir(stage)
        try:
            return builder(output, *args)
        finally:
            os.chdir(root)


def build_sdist(sdist_directory, config_settings=None):
    return _build(buildapi.build_sdist, sdist_directory, config_settings)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _build(buildapi.build_wheel, wheel_directory, config_settings, metadata_directory)
