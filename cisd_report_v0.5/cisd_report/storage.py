"""Where assessments are kept: a Dataiku Managed Folder (or a local folder for tests).

Everything the web app saves goes through these four operations, so the
storage can be swapped without touching the workflow.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional


class Storage:
    def read(self, path: str) -> Optional[bytes]:
        raise NotImplementedError

    def write(self, path: str, data: bytes) -> None:
        raise NotImplementedError

    def list(self, prefix: str = "/") -> List[str]:
        raise NotImplementedError

    def delete(self, path: str) -> None:
        raise NotImplementedError

    # helpers -----------------------------------------------------------------
    def read_json(self, path: str, default=None):
        data = self.read(path)
        return json.loads(data.decode("utf-8")) if data is not None else default

    def write_json(self, path: str, obj) -> None:
        self.write(path, json.dumps(obj, ensure_ascii=False, indent=1, default=str).encode("utf-8"))


class LocalStorage(Storage):
    """A folder on disk (tests, local runs)."""

    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, path: str) -> Path:
        return self.root / path.lstrip("/")

    def read(self, path):
        p = self._p(path)
        return p.read_bytes() if p.exists() else None

    def write(self, path, data):
        p = self._p(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def list(self, prefix="/"):
        base = self._p(prefix)
        if not base.exists():
            return []
        return sorted("/" + str(p.relative_to(self.root)).replace(os.sep, "/")
                      for p in base.rglob("*") if p.is_file() and not p.name.endswith(".tmp"))

    def delete(self, path):
        p = self._p(path)
        if p.exists():
            p.unlink()


class FolderStorage(Storage):
    """A Dataiku Managed Folder."""

    def __init__(self, folder_id: str):
        import dataiku
        self.folder = dataiku.Folder(folder_id)

    def read(self, path):
        try:
            with self.folder.get_download_stream(path) as f:
                return f.read()
        except Exception:
            return None

    def write(self, path, data):
        self.folder.upload_data(path, data)

    def list(self, prefix="/"):
        return sorted(p for p in self.folder.list_paths_in_partition() if p.startswith(prefix))

    def delete(self, path):
        try:
            self.folder.delete_path(path)
        except Exception:
            pass
