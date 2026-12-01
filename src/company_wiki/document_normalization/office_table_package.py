"""Bounded, read-only inventory for Office table extraction."""

from __future__ import annotations

import io
import posixpath
from typing import Any
import zipfile

from company_wiki.parser_adapters import read_native_office_xml

from .limits import MAX_ZIP_MEMBERS


MAX_XML_PART_BYTES = 16 * 1024 * 1024


class OfficeTablePackage:
    """Read-only view of one OOXML ZIP with the repository's safety checks."""

    def __init__(self, original: bytes) -> None:
        try:
            archive = zipfile.ZipFile(io.BytesIO(original))
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValueError("invalid archive") from exc
        self.__archive = archive
        self.__parts: dict[str, zipfile.ZipInfo] = {}
        try:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_MEMBERS:
                raise ValueError("archive member limit exceeded")
            for info in infos:
                name = info.filename
                normalized = posixpath.normpath(name.replace("\\", "/"))
                if (
                    normalized.startswith(("/", ".."))
                    or ":" in normalized
                    or (not info.is_dir() and normalized != name)
                ):
                    raise ValueError("unsafe archive member")
                if normalized in self.__parts:
                    raise ValueError("duplicate archive member")
                if info.flag_bits & 1:
                    raise ValueError("encrypted archive member")
                self.__parts[normalized] = info
        except Exception:
            archive.close()
            raise

    def has(self, name: str) -> bool:
        return name in self.__parts

    def read(self, name: str) -> bytes:
        info = self.__parts[name]
        if info.file_size > MAX_XML_PART_BYTES:
            raise ValueError("archive part too large")
        with self.__archive.open(info) as stream:
            return stream.read(MAX_XML_PART_BYTES + 1)

    def xml(self, name: str) -> Any:
        return read_native_office_xml(self.read(name))

    def close(self) -> None:
        self.__archive.close()

    def __enter__(self) -> "OfficeTablePackage":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
