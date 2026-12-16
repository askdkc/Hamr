"""Audit declared part revisions and derived caches across a film's cuts."""

from pathlib import Path

from pydantic import Field

from .project import Record, Sha, Text, read_json, sha256


class Revision(Record):
    file: Text
    sha256: Sha


class Variant(Revision):
    parent: Sha


class Part(Revision):
    variants: dict[Text, Variant] = Field(default_factory=dict)


class Use(Revision):
    state: Text | None = None


class Cache(Revision):
    inputs: dict[Text, Sha] = Field(min_length=1)


class Cut(Record):
    parts: dict[Text, Use] = Field(min_length=1)
    caches: list[Cache] = Field(default_factory=list)


class Asset(Record):
    parts: dict[Text, Part] = Field(min_length=1)
    cuts: dict[Text, Cut] = Field(min_length=1)


class Registry(Record):
    assets: dict[Text, Asset] = Field(min_length=1)


def audit(path: Path, cut: str) -> dict:
    digest = sha256(path)
    registry = Registry.model_validate(read_json(path))
    if not any(cut in asset.cuts for asset in registry.assets.values()):
        raise ValueError(f"No asset references for cut {cut}")
    hashes = {}
    findings = []
    dependencies = {}

    def actual(revision):
        source = (path.parent / revision.file).resolve()
        if source not in hashes:
            hashes[source] = sha256(source) if source.is_file() else None
        return hashes[source]

    for key, asset in registry.assets.items():
        index = dependencies[key] = {}
        for name, master in asset.parts.items():
            index[name] = dict(master=master.model_dump(), uses=[])
            if actual(master) != master.sha256:
                findings.append(
                    dict(
                        asset=key,
                        part=name,
                        error="changed_master",
                        file=master.file,
                        expected=master.sha256,
                        actual=actual(master),
                    )
                )
        for label, shot in asset.cuts.items():
            if shot.parts.keys() - asset.parts.keys():
                raise ValueError(f"Unregistered parts for {key} in {label}")
            # A cache derived from an obsolete part can match the local file
            # and still require rebuilding against the registered master.
            verified = {}
            for name, master in asset.parts.items():
                item = shot.parts.get(name)
                entry = dict(asset=key, part=name, cut=label)
                if not item:
                    findings.append(dict(**entry, error="missing_part"))
                    continue
                caches = [c.file for c in shot.caches if name in c.inputs]
                index[name]["uses"].append(dict(cut=label, **item.model_dump(), caches=caches))
                target: Revision = master
                if item.state:
                    variant = master.variants.get(item.state)
                    if (
                        not variant
                        or variant.parent != master.sha256
                        or actual(variant) != variant.sha256
                    ):
                        findings.append(dict(**entry, error="invalid_state", state=item.state))
                        continue
                    target = variant
                if item.sha256 != target.sha256 or actual(item) != target.sha256:
                    findings.append(
                        dict(
                            **entry,
                            error="wrong_revision",
                            file=item.file,
                            expected=target.sha256,
                            declared=item.sha256,
                            actual=actual(item),
                        )
                    )
                elif actual(master) == master.sha256:
                    verified[name] = item.sha256
            for cache in shot.caches:
                stale = [name for name, pin in cache.inputs.items() if verified.get(name) != pin]
                if stale or actual(cache) != cache.sha256:
                    findings.append(
                        dict(
                            asset=key,
                            cut=label,
                            file=cache.file,
                            error="stale_cache",
                            parts=stale,
                            expected=cache.sha256,
                            actual=actual(cache),
                        )
                    )
    if sha256(path) != digest:
        raise ValueError("Changed asset registry")
    return dict(
        file=str(path.resolve()),
        sha256=digest,
        dependencies=dependencies,
        findings=findings,
        status="fail" if findings else "pass",
    )
