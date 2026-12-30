"""Private app payload identity. Includes directories and links as well as files."""
import hashlib
import os

from .build_wine import digest, require


def inventory_digest(lib, paths):
    """Bind each component's bytes or exact relative link to its name."""
    manifest = hashlib.sha256()
    for rel in sorted(paths):
        entry = lib / rel
        require(entry.parent.resolve() == entry.parent, "Redirected payload directory.")
        if entry.is_symlink():
            link = os.readlink(entry)
            require(not os.path.isabs(link) and entry.resolve(strict=True).is_relative_to(lib),
                    "Runtime link leaves the library.")
            value = "link " + link
        elif entry.is_dir():
            value = "dir"
        else:
            require(entry.is_file(), "Expected a runtime file.")
            value = "file " + digest(entry)
        manifest.update(os.fsencode(rel) + b"\0" + os.fsencode(value) + b"\0")
    return manifest.hexdigest()
