"""Machine-readable capability map for the creative agent, not a plug-in loader."""

SERVICES = (
    (
        "procedural-objects",
        "in-world",
        "world generate; world checkout",
        "Revolve or sweep profiles, instance local meshes and recover editable revisions",
    ),
    (
        "procedural-world",
        "in-world",
        "world generate; world query; world simulate; world repair; world revise",
        "Metric worlds, instances, impact response, multi-view diagnoses and revisions",
    ),
    (
        "procedural-preview",
        "in-world",
        "world explore; world inspect; world render; world check-take",
        "Three.js WebGPU exploration and resumable technical Cycles captures of World v2",
    ),
    (
        "film-direction",
        "in-world",
        "world cues; world studio proof; world verify",
        "Story beats, cut bridges, sound cues and exact repeated crops for playback review",
    ),
    (
        "direction",
        "approval-gated",
        "board lock; world go",
        "Astra boards with one shot panel per shot and user GO",
    ),
    (
        "light-table",
        "in-world",
        "world studio new, proof, take, verify, pack, schema",
        "Compare lighting directions at shared frame times and develop one editable technical cut",
    ),
    (
        "geometry",
        "in-world",
        "model; build; world models",
        "Sculta solids, pinned mesh packets and GLB scenes with PBR, skins and animation",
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
        "Lens, eased camera tracks, rack focus and an absolute edit timeline",
    ),
    (
        "motion",
        "in-world",
        "world models + wind",
        "Absolute spin, translation and gust-driven sheet flutter",
    ),
    (
        "sound",
        "in-world",
        "world render master",
        "Gust ambience and editable frame-scored music on a continuous 48 kHz clock",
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
        "artwork-surface",
        "in-world",
        "board reconstruct",
        "Relightable color and optical attributes on reconstructed subjects with a Metal study",
    ),
    (
        "skeletal-animation",
        "standalone",
        "direct sandbox init --template ozz",
        "C++ ozz joint sampling, Metal skinning and shaded RGBA previews",
    ),
    (
        "sandbox",
        "standalone",
        "direct sandbox init / run",
        "Per-scene C++ and Metal preview with optional PNG plates",
    ),
    (
        "threejs-preview",
        "standalone",
        "direct preview",
        "Offline camera and pose checks for authored Metal recipes with astrmesh/1 assets",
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
