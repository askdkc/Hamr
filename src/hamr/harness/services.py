"""Machine-readable capability map for the creative agent, not a plug-in loader."""

SERVICES = (
    (
        "direction",
        "approval-gated",
        "board lock; world go",
        "Astra boards with one shot panel per shot and user GO",
    ),
    (
        "geometry",
        "in-world",
        "world models",
        "Local pinned mesh packets and editable primitives in SI coordinates",
    ),
    (
        "background",
        "in-world",
        "world models + sky",
        "Editable sets, props, environment field and shot visibility",
    ),
    (
        "surface",
        "in-world",
        "world materials",
        "Catalog shaders and pinned sRGB albedo with packed texture data",
    ),
    ("lighting", "in-world", "world lights", "Sun and area lights with explicit shot selection"),
    (
        "camera",
        "in-world",
        "world cameras + shots",
        "Lens, focus, camera tracks and an absolute edit timeline",
    ),
    (
        "motion",
        "in-world",
        "world models + wind",
        "Object translation and pinned sheet flutter driven by one gust",
    ),
    (
        "sound",
        "in-world",
        "world render master",
        "Original gust-modulated 48 kHz PCM aligned with shot boundaries",
    ),
    (
        "render",
        "in-world",
        "world run; world verify",
        "Cycles Metal, cached shot jobs and decoded audio/video verification",
    ),
    (
        "review",
        "approval-gated",
        "world review",
        "Separate Astra and user reviews against published board and cut pins",
    ),
    (
        "character-rig",
        "standalone",
        "master; eyes; costume",
        "Rig and reference modeling tools, not imported into world yet",
    ),
    (
        "groom",
        "standalone",
        "surface metal-curves",
        "Native strand shading, not a world renderer integration",
    ),
    (
        "contact",
        "standalone",
        "surface garment-contact; surface shoulder-fit",
        "Local contact and fitting, not global world physics",
    ),
    (
        "native-shots",
        "standalone",
        "direct render --backend metal",
        "Authored geometry, not interchangeable with Cycles for a world",
    ),
)


def capabilities():
    return {
        "version": "astrally.world-services/1",
        "services": [
            dict(zip(("id", "status", "entry", "contract"), service, strict=True))
            for service in SERVICES
        ],
    }
