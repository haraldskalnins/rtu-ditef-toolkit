"""Select the profile used by the current thesis engine."""
from pathlib import Path

from . import rtu_ditef as profile
from .rtu_ditef.build import package, style_opts
from .rtu_ditef.renderer import Renderer, WORK_TYPES
from .rtu_ditef.validator import pre_validate, post_validate, read_labels

PROFILE = Path(profile.__file__).resolve().parent
DOCUMENT_CLASS = profile.DOCUMENT_CLASS
BUILD_RESOURCES = profile.BUILD_RESOURCES
MAX_SECTION_DEPTH = profile.MAX_SECTION_DEPTH
