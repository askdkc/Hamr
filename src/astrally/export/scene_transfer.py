"""Keep glTF scene, skin, UV, material and motion bindings while updating Sculta geometry."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from astrally.export.vrm_validator import parse_vrm_bytes
from astrally.movie.project import read_json


class Glb:
    """Self-contained glTF 2.0, with append-only edits to the binary buffer."""

    def __init__(self, raw: bytes):
        self.doc = parse_vrm_bytes(raw)
        if not isinstance(self.doc, dict) or self.doc.get("asset", {}).get("version") != "2.0":
            raise ValueError("Expected a glTF 2.0 document")
        pos = 20 + struct.unpack_from("<I", raw, 12)[0]
        if pos + 8 > len(raw) or struct.unpack_from("<I", raw, 8)[0] != len(raw):
            raise ValueError("Invalid GLB length")
        size, tag = struct.unpack_from("<I4s", raw, pos)
        buffers = self.doc.get("buffers", [])
        if (
            tag != b"BIN\0"
            or pos + 8 + size != len(raw)
            or len(buffers) != 1
            or "uri" in buffers[0]
            or not 0 <= size - buffers[0]["byteLength"] <= 3
            or any("uri" in row for row in self.doc.get("images", []))
        ):
            raise ValueError("Expected one self-contained GLB with embedded textures")
        if not self.doc.get("meshes"):
            raise ValueError("GLB has no meshes")
        self.data = bytearray(raw[pos + 8 :])
        for view in self.doc.get("bufferViews", []):
            offset, length = view.get("byteOffset", 0), view["byteLength"]
            if (
                view["buffer"] != 0
                or offset < 0
                or length < 1
                or offset + length > buffers[0]["byteLength"]
            ):
                raise ValueError("Invalid GLB buffer view")

    def append(self, payload: bytes) -> int:
        views = self.doc.setdefault("bufferViews", [])
        views.append(dict(buffer=0, byteOffset=len(self.data), byteLength=len(payload)))
        self.data.extend(payload)
        self.data.extend(bytes(-len(self.data) % 4))
        return len(views) - 1

    def pack(self) -> bytes:
        self.doc["buffers"][0]["byteLength"] = len(self.data)
        info = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode()
        info += b" " * (-len(info) % 4)
        return b"".join(
            [
                struct.pack(
                    "<4sIII4s",
                    b"glTF",
                    2,
                    28 + len(info) + len(self.data),
                    len(info),
                    b"JSON",
                ),
                info,
                struct.pack("<I4s", len(self.data), b"BIN\0"),
                self.data,
            ]
        )

    def array(self, index: int, kind: str) -> np.ndarray:
        acc = self.doc["accessors"][index]
        if "sparse" in acc or acc["type"] != kind or "bufferView" not in acc:
            raise ValueError(f"Expected a dense {kind} accessor")
        view = self.doc["bufferViews"][acc["bufferView"]]
        if view.get("extensions", {}).get("EXT_meshopt_compression"):
            raise ValueError("Decompress geometry before transferring a rig")
        dtype = {5121: "u1", 5123: "<u2", 5125: "<u4"} if kind == "SCALAR" else {5126: "<f4"}
        dt = np.dtype(dtype[acc["componentType"]])
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[kind]
        step = width * dt.itemsize
        stride = view.get("byteStride", step)
        start, n = acc.get("byteOffset", 0), acc["count"]
        if (
            n <= 0
            or start < 0
            or stride < step
            or start + (n - 1) * stride + step > view["byteLength"]
        ):
            raise ValueError("GLB accessor exceeds its buffer view")
        return np.ndarray(
            (n, width),
            dt,
            self.data,
            view.get("byteOffset", 0) + start,
            strides=(stride, dt.itemsize),
        )

    def indices(self, primitive: dict, count: int) -> np.ndarray:
        if primitive.get("mode", 4) != 4 or "KHR_draco_mesh_compression" in primitive.get(
            "extensions", {}
        ):
            raise ValueError("Transfer requires uncompressed triangle meshes")
        if "indices" not in primitive:
            return np.arange(count)
        return self.array(primitive["indices"], "SCALAR").ravel()

    def named_meshes(self, *, data_names=False) -> dict:
        meshes = {}
        for node in self.doc["nodes"]:
            if "mesh" not in node:
                continue
            item = self.doc["meshes"][node["mesh"]] if data_names else node
            name = item.get("name")
            if not name or name in meshes:
                raise ValueError("Transfer requires unique mesh node names")
            meshes[name] = node["mesh"]
        return meshes

    def update_geometry(self, source: Glb) -> None:
        """Update bind-local geometry only. Preserve the donor's entire node graph."""
        dst, src = self.named_meshes(), source.named_meshes()
        # Blender may insert an empty with the original name and rename
        # the skinned object to <name>.001. The mesh data keeps the name.
        if dst.keys() != src.keys():
            dst = self.named_meshes(data_names=True)
        if not dst or dst.keys() != src.keys():
            raise ValueError(f"Mesh node names differ: {sorted(dst.keys() ^ src.keys())}")
        metadata = {
            n["name"]: n.get("extras", {}).get("sculta") for n in source.doc["nodes"] if "mesh" in n
        }
        for node in self.doc["nodes"]:
            if "mesh" in node:
                key = node.get("name")
                if key not in src:
                    key = self.doc["meshes"][node["mesh"]].get("name")
                if metadata.get(key):
                    node.setdefault("extras", {})["sculta"] = metadata[key]
        seen = {}
        for name, mesh_id in dst.items():
            if mesh_id in seen:
                if seen[mesh_id] != src[name]:
                    raise ValueError(f"Shared donor mesh has conflicting edits at {name}")
                continue
            seen[mesh_id] = src[name]
            donor = self.doc["meshes"][mesh_id]["primitives"]
            fresh = source.doc["meshes"][src[name]]["primitives"]
            if len(donor) != len(fresh):
                raise ValueError(f"Primitive count changed on {name}")
            for old, new in zip(donor, fresh, strict=True):
                attrs, incoming = old["attributes"], new["attributes"]
                n = self.doc["accessors"][attrs["POSITION"]]["count"]
                count = source.doc["accessors"][incoming["POSITION"]]["count"]
                if n != count or not np.array_equal(self.indices(old, n), source.indices(new, n)):
                    raise ValueError(f"Topology changed on {name}. Rebind before transfer.")
                incoming_pos = source.array(incoming["POSITION"], "VEC3")
                previous_pos = self.array(attrs["POSITION"], "VEC3").copy()
                if np.array_equal(previous_pos, incoming_pos):
                    continue
                for semantic in ("POSITION", "NORMAL"):
                    if semantic not in incoming:
                        continue
                    values = source.array(incoming[semantic], "VEC3")
                    view = self.append(values.tobytes())
                    acc = dict(bufferView=view, componentType=5126, count=n, type="VEC3")
                    if semantic == "POSITION":
                        acc.update(
                            min=values.min(axis=0).tolist(),
                            max=values.max(axis=0).tolist(),
                        )
                    attrs[semantic] = len(self.doc["accessors"])
                    self.doc["accessors"].append(acc)
                # Donor UVs can differ from the generated UVs. Let the importer
                # regenerate the tangent basis when the underlying shape changes.
                if not any("TANGENT" in target for target in old.get("targets", [])):
                    attrs.pop("TANGENT", None)

    def materials(self, path: Path) -> None:
        """Apply glTF material fields by name, embedding local PNG/JPEG texture files."""
        root = path.resolve().parent
        images = {}
        used = set(self.doc.get("extensionsUsed", []))

        def texture(value):
            file = (root / value).resolve()
            if not file.is_relative_to(root):
                raise ValueError("Texture must be inside the material directory")
            if file not in images:
                with Image.open(file) as image:
                    mime = {"PNG": "image/png", "JPEG": "image/jpeg"}.get(image.format)
                    image.verify()
                if not mime:
                    raise ValueError("Use PNG or JPEG texture maps")
                rows = self.doc.setdefault("images", [])
                rows.append(
                    dict(
                        name=file.stem,
                        bufferView=self.append(file.read_bytes()),
                        mimeType=mime,
                    )
                )
                textures = self.doc.setdefault("textures", [])
                textures.append(dict(source=len(rows) - 1))
                images[file] = len(textures) - 1
            return images[file]

        def merge(dst, patch):
            for key, value in patch.items():
                if key == "extensions":
                    used.update(value)
                if isinstance(value, dict):
                    if key.endswith("Texture") and "file" in value:
                        value = dict(value)
                        value["index"] = texture(value.pop("file"))
                    merge(dst.setdefault(key, {}), value)
                else:
                    dst[key] = value

        for name, patch in read_json(path).items():
            if not isinstance(patch, dict):
                raise ValueError(f"Expected glTF properties for material {name}")
            matches = [m for m in self.doc.get("materials", []) if m.get("name") == name]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one material named {name!r}")
            index = self.doc["materials"].index(matches[0])
            merge(matches[0], patch)
            for mesh in self.doc["meshes"]:
                for prim in mesh["primitives"]:
                    if prim.get("material") == index:
                        self._check_maps(matches[0], prim["attributes"])
        if used:
            self.doc["extensionsUsed"] = sorted(used)

    def _check_maps(self, material, attributes):
        for key, row in material.items():
            if not isinstance(row, dict):
                continue
            if key.endswith("Texture"):
                uv = (
                    row.get("extensions", {})
                    .get("KHR_texture_transform", {})
                    .get("texCoord", row.get("texCoord", 0))
                )
                if f"TEXCOORD_{uv}" not in attributes:
                    raise ValueError(f"{key} needs UV set {uv}. Add | unwrap() in Sculta.")
                if not 0 <= row["index"] < len(self.doc["textures"]):
                    raise ValueError(f"Invalid texture index on {key}")
            self._check_maps(row, attributes)
