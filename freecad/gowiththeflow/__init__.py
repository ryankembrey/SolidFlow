# SPDX-License-Identifier: LGPL-2.1-or-later
"""The workbench's name before 0.7 (Go With the Flow). A document saved then names its
objects' classes as freecad.gowiththeflow.objects.<module>; this makes each of those names
the same module of freecad.SolidFlow, so the document opens as it was. Nothing is imported
until a document asks."""

import importlib
import importlib.abc
import importlib.util
import sys

OLD = __name__ + ".objects"
NEW = "freecad.SolidFlow.objects"


class _Alias(importlib.abc.Loader):
    def __init__(self, real):
        self.real = real
        self.spec = None

    def create_module(self, spec):
        module = importlib.import_module(self.real)
        self.spec = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self.spec         # the module keeps its own name


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name != OLD and not name.startswith(OLD + "."):
            return None
        real = NEW + name[len(OLD):]
        found = importlib.util.find_spec(real)
        if found is None:
            return None
        return importlib.util.spec_from_loader(name, _Alias(real),
                                               is_package=found.submodule_search_locations is not None)


if not any(isinstance(f, _Finder) for f in sys.meta_path):
    sys.meta_path.insert(0, _Finder())
