from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    ext: str
    encoder: str
    codec: str
    pixel: str
    options: str
    alpha: bool = False
    profile: str | None = None


PROFILES = {
    "ffv1": Profile("mkv", "ffv1", "ffv1", "gbrap16le", "-level 3 -slicecrc 1", True),
    "prores-hq": Profile("mov", "prores_ks", "prores", "yuv422p10le", "-profile:v 3", profile="HQ"),
    "prores-4444": Profile(
        "mov", "prores_ks", "prores", "yuva444p10le", "-profile:v 4 -alpha_bits 16", True, "4444"
    ),
    "prores-xq": Profile(
        "mov", "prores_ks", "prores", "yuva444p10le", "-profile:v 5 -alpha_bits 16", True, "XQ"
    ),
    "dnxhr-hqx": Profile(
        "mov", "dnxhd", "dnxhd", "yuv422p10le", "-profile:v dnxhr_hqx", profile="DNXHR HQX"
    ),
    "dnxhr-444": Profile(
        "mov", "dnxhd", "dnxhd", "yuv444p10le", "-profile:v dnxhr_444", profile="DNXHR 444"
    ),
    "h264": Profile("mp4", "libx264", "h264", "yuv420p", "-crf 15 -preset medium"),
    "hevc": Profile(
        "mp4",
        "libx265",
        "hevc",
        "yuv420p10le",
        "-crf 16 -tag:v hvc1 -x265-params log-level=error",
        profile="Main 10",
    ),
    "av1": Profile("mp4", "libsvtav1", "av1", "yuv420p10le", "-crf 19 -preset 6"),
}
