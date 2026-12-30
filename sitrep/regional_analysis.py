from pathlib import Path
from threading import Lock

import common
from .regions import contains, identifier, point


LOCK = Lock()


def _path(slug):
    folder = Path(common.STATE).absolute() / 'data' / 'region-rules'
    if folder.resolve() != folder:
        raise ValueError('Keep area rules in a directory without links.')
    return folder / (identifier(slug) + '.json')


