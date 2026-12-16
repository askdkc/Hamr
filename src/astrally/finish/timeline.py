"""One rational edit clock for image sequences, typography and PCM stems."""

import wave
from fractions import Fraction
from typing import Literal

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import Field

from astrally.movie.project import Dimension, Name, Record, Text

from .composite import Node, blend, linear


class Span(Record):
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Clip(Span):
    id: Name
    track: int = Field(default=0, ge=0)
    first: int = Field(default=0, ge=0)
    speed: Text = "1"
    ramp: Text | None = None
    transition: Literal["cut", "dissolve", "wipe", "dip"] = "cut"
    fade_in: int = Field(default=0, ge=0)
    fade_out: int = Field(default=0, ge=0)
    nodes: list[Node] = Field(min_length=1)
    proxy_nodes: list[Node] | None = Field(default=None, min_length=1)

    def source_frame(self, frame):
        # Sum a linear ramp analytically. The final interval has speed 'ramp'.
        i = frame - self.start
        speed = Fraction(self.speed)
        pos = self.first + i * speed
        if self.ramp:
            pos += (
                (Fraction(self.ramp) - speed)
                * i
                * (i - 1)
                / (2 * max(1, self.end - self.start - 2))
            )
        if pos < 0:
            raise ValueError(f"Negative source frame on {self.id}")
        return pos.numerator // pos.denominator


class Sound(Span):
    stem: Name
    path: Text
    offset: int = Field(default=0, ge=0)
    delay: int = Field(default=0, ge=0)
    gain: float = Field(default=1, ge=0, le=16, allow_inf_nan=False)


class Title(Span):
    text: Text
    ruby: Text | None = None
    vertical: bool = False
    roll: bool = False
    burn: bool = True
    size: int = Field(default=40, ge=4, le=1024)
    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.85, ge=0, le=1)


class Edit(Record):
    fps: Text
    size: list[Dimension] = Field(min_length=2, max_length=2)
    proxy_size: list[Dimension] | None = Field(None, min_length=2, max_length=2)
    clips: list[Clip] = Field(min_length=1)
    audio: list[Sound] = Field(default_factory=list)
    titles: list[Title] = Field(default_factory=list)
    font: Text | None = None
    grade: list[Node] = Field(default_factory=list)
    black: list[Span] = Field(default_factory=list)
    holds: list[Span] = Field(default_factory=list)

    @property
    def frames(self):
        return max(c.end for c in self.clips)

    def tick(self, f, rate=48000):
        return round(Fraction(f * rate) / Fraction(self.fps))

    def intervals(self):
        """Yield half-open spans in a checked edit, preserving compositing order."""
        if all(c.track == 0 and c.transition == "cut" for c in self.clips):
            for clip in self.clips:
                yield clip.start, clip.end, [clip]
            return
        starts = {}
        edges = set()
        for clip in self.clips:
            starts.setdefault(clip.start, []).append(clip)
            edges.update((clip.start, clip.end))
        cuts = sorted(edges)
        active = []
        for a, b in zip(cuts, cuts[1:], strict=False):
            active = [clip for clip in active if clip.end > a]
            active.extend(starts.get(a, ()))
            active.sort(key=lambda c: c.track)  # Stable, incoming shot follows outgoing.
            yield a, b, active

    def picture_frames(self):
        for start, end, active in self.intervals():
            for frame in range(start, end):
                yield frame, active

    def check(self):
        if not 1 <= Fraction(self.fps) <= 240:
            raise ValueError("Invalid frame rate")
        if len({c.id for c in self.clips}) != len(self.clips):
            raise ValueError("Duplicate shot identity")
        frames = self.frames
        for s in self.clips + self.audio + self.titles + self.black + self.holds:
            if not s.start < s.end <= frames:
                raise ValueError(f"Invalid edit span {s.start}..{s.end}")
        self.clips.sort(key=lambda c: (c.track, c.start))
        previous = {}
        older_end = {}
        for c in self.clips:
            prev = previous.get(c.track)
            join = prev.end if prev else 0
            if c.track == 0 and join < c.start:
                raise ValueError("Gap in primary video")
            if c.end <= join or c.fade_in + c.fade_out > c.end - c.start:
                raise ValueError(f"Invalid duration on {c.id}")
            if (join > c.start) != (c.transition != "cut"):
                raise ValueError(f"Expected an explicit overlap for transition on {c.id}")
            if join > c.start and (join - c.start < 3 or c.start <= prev.start):
                raise ValueError("Transition needs three frames and ordered shots")
            # Ends increase strictly on each track. Only the penultimate end matters.
            if older_end.get(c.track, 0) > c.start:
                raise ValueError("Triple overlap")
            older_end[c.track] = join
            previous[c.track] = c
        if 0 not in previous or previous[0].end != frames:
            raise ValueError("Missing primary video coverage")
        for t in self.titles:
            if any(ch in t.text for ch in ("\r", "{", "}", "\\", "\n\n")):
                raise ValueError("Unsupported control characters in subtitle")
            if (
                any(ord(ch) < 32 and ch != "\n" for ch in t.text)
                or t.ruby
                and any(ord(ch) < 32 for ch in t.ruby)
            ):
                raise ValueError("Invalid caption or ruby")
            if t.burn and self.font is None:
                raise ValueError("Burned titles require an explicit font")


def transition(a, b, clip, i, last):
    t = i / last
    if clip.transition == "wipe":
        w = a.shape[1]
        return np.where((np.arange(w) < round(w * t))[None, :, None], b, a)
    if clip.transition == "dip":
        out = (a if t < 0.5 else b).copy()
        mid = last // 2
        out[..., :3] *= (mid - i) / mid if i <= mid else (i - mid) / (last - mid)
        return out
    return blend(a, b, t)


def compose(active, frame, fetch):
    layers = {}
    for c in active:
        image = fetch(c, c.source_frame(frame)).copy()
        k = 1.0
        if frame - c.start < c.fade_in:
            k = (frame - c.start) / max(1, c.fade_in - 1)
        elif c.end - frame <= c.fade_out:
            k = (c.end - frame - 1) / max(1, c.fade_out - 1)
        if c.track:
            image[..., 3] *= k
        else:
            image[..., :3] *= k
        if c.track in layers:
            prev, a = layers[c.track]
            image = transition(a, image, c, frame - c.start, prev.end - c.start - 1)
        layers[c.track] = c, image
    _, image = layers.pop(0)
    for _, overlay in layers.values():
        image = blend(image, overlay, 1, over=True)
    return image


def title_layer(t, font, size, scale, frame):
    canvas = Image.new("RGBA", size)
    draw = ImageDraw.Draw(canvas)
    px = max(4, round(t.size * scale))
    x, y = round(t.x * size[0]), round(t.y * size[1])
    lines = t.text.split("\n")
    step = round(px * 1.3)
    if t.roll:
        distance = size[1] + step * len(lines)
        y = size[1] + step // 2 - round(distance * (frame - t.start) / max(1, t.end - t.start - 1))
        y += step * (len(lines) - 1) // 2

    def put(text, x, y, px):
        face = ImageFont.truetype(str(font), px)
        opts = dict(
            font=face, fill="white", anchor="mm", stroke_fill="black", stroke_width=max(1, px // 20)
        )

        def glyph(x, y, ch):
            left, top, right, bottom = draw.textbbox(
                (x, y), ch, font=face, anchor="mm", stroke_width=opts["stroke_width"]
            )
            if left < 0 or right > size[0] or (not t.roll and (top < 0 or bottom > size[1])):
                raise ValueError(f"Title outside picture: {t.text}")
            draw.text((x, y), ch, **opts)

        if t.vertical:
            for j, ch in enumerate(text):
                glyph(x, y + round(px * (j - (len(text) - 1) / 2)), ch)
        else:
            glyph(x, y, text)

    for i, line in enumerate(lines):
        d = round(step * (i - (len(lines) - 1) / 2))
        put(line, x - d if t.vertical else x, y if t.vertical else y + d, px)
    if t.ruby:
        d = round(0.85 * px + step * (len(lines) - 1) / 2)
        put(t.ruby, x + d if t.vertical else x, y if t.vertical else y - d, max(4, px // 2))
    p = np.asarray(canvas).astype("f") / 255
    p[..., :3] = linear(p[..., :3])
    return p


def captions(edit, work):
    if not edit.titles:
        return
    srt, vtt, ass = (
        [],
        ["WEBVTT\n"],
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {edit.size[0]}",
            f"PlayResY: {edit.size[1]}",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding",
            "Style: Default,Hiragino Sans,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
            "0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ],
    )

    def stamp(f, sep=".", rate=1000):
        sec, sub = divmod(edit.tick(f, rate), rate)
        return (
            f"{sec // 3600:02}:{sec // 60 % 60:02}:{sec % 60:02}{sep}{sub:03}"
            if rate == 1000
            else (f"{sec // 3600}:{sec // 60 % 60:02}:{sec % 60:02}.{sub:02}")
        )

    for i, t in enumerate(sorted(edit.titles, key=lambda t: t.start), 1):
        a, b = t.start, t.end
        if edit.tick(a, 100) >= edit.tick(b, 100):
            raise ValueError("Caption shorter than ASS precision")
        srt.append(f"{i}\n{stamp(a, ',')} --> {stamp(b, ',')}\n{t.text}\n")
        vertical = " vertical:rl" if t.vertical else ""
        from html import escape

        text = escape(t.text)
        if t.ruby:
            text = f"<ruby>{text}<rt>{escape(t.ruby)}</rt></ruby>"
        vtt.append(f"{stamp(a)} --> {stamp(b)}{vertical}\n{text}\n")
        x, y = round(edit.size[0] * t.x), round(edit.size[1] * t.y)
        text = ("\n".join(t.text) if t.vertical else t.text).replace("\n", r"\N")
        ass.append(
            f"Dialogue: 0,{stamp(a, rate=100)},{stamp(b, rate=100)},Default,,0,0,0,,"
            + rf"{{\pos({x},{y})\fs{t.size}}}"
            + text
        )
    for ext, rows in (("srt", srt), ("vtt", vtt), ("ass", ass)):
        path = work / f"subtitles.{ext}"
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        if path.read_text(encoding="utf-8") != "\n".join(rows) + "\n":
            raise ValueError("Missing subtitle data")


def pcm(src, n):
    channels, width = src.getnchannels(), src.getsampwidth()
    raw = src.readframes(n)
    if channels not in (1, 2) or width not in (2, 3, 4) or len(raw) != n * channels * width:
        raise ValueError("Expected complete mono/stereo 16/24/32 bit PCM")
    if width == 3:
        data = np.frombuffer(raw, "u1").reshape(-1, 3).astype("i")
        values = (data[:, 2] << 24 | data[:, 1] << 16 | data[:, 0] << 8) / 2**31
    else:
        values = np.frombuffer(raw, f"<i{width}") / 2 ** (width * 8 - 1)
    return values.reshape(-1, channels)


def mix(edit, assets):
    from contextlib import ExitStack

    names = sorted({c.stem for c in edit.audio})
    if "mix" in names:
        raise ValueError("Reserved stem name 'mix'")
    total = edit.tick(edit.frames)
    with ExitStack() as stack:
        outs = {}
        for stem in [*names, "mix"]:
            out = stack.enter_context(wave.open(str(assets.work / f"{stem}.wav"), "wb"))
            out.setparams((2, 3, 48000, total, "NONE", ""))
            outs[stem] = out
        cues = []
        for c in edit.audio:
            start = edit.tick(c.start) + c.delay
            end = edit.tick(c.end)
            path = assets.path(c.path)
            with wave.open(str(path), "rb") as src:
                if (
                    src.getframerate() != 48000
                    or start >= end
                    or c.offset + end - start > src.getnframes()
                ):
                    raise ValueError(f"Short or mistimed 48 kHz source {c.path}")
            cues.append((c, start, end, path))
        peak = 0.0
        for pos in range(0, total, 48000):
            stop = min(pos + 48000, total)
            tracks = {k: np.zeros((stop - pos, 2)) for k in outs}
            for c, start, end, path in cues:
                a, b = max(start, pos), min(end, stop)
                if a < b:
                    with wave.open(str(path), "rb") as src:
                        src.setpos(c.offset + a - start)
                        tracks[c.stem][a - pos : b - pos] += pcm(src, b - a) * c.gain
            for name in names:
                tracks["mix"] += tracks[name]
            peak = max(peak, float(np.abs(tracks["mix"]).max()))
            for name, out in outs.items():
                data = np.rint(tracks[name] * 2**23)
                if data.min() < -(2**23) or data.max() >= 2**23:
                    raise ValueError(f"Clipped {name} near sample {pos}")
                out.writeframesraw(data.astype("<i4").view("u1").reshape(-1, 4)[:, :3].tobytes())
    for name in outs:
        with wave.open(str(assets.work / f"{name}.wav"), "rb") as src:
            if src.getparams()[:4] != (2, 3, 48000, total):
                raise ValueError(f"Incorrect stem {name}")
    return dict(
        samples=total,
        peak=peak,
        stems=names,
        events=[dict(stem=c.stem, start=a, end=b) for c, a, b, _ in cues],
    )


def exchange(edit, work):
    import opentimelineio as otio

    schema = otio.schema
    timeline = schema.Timeline(name="Astrally")
    timeline.metadata["astrally"] = edit.model_dump()
    fps = float(Fraction(edit.fps))

    # Native, resolved picture edits plus editable per-stem WAVs. The authoring
    # metadata holds the unflattened layer graphs and the exact source mapping.
    def span(t, n, rate):
        return otio.opentime.TimeRange(
            otio.opentime.RationalTime(t, rate), otio.opentime.RationalTime(n, rate)
        )

    track = schema.Track(name="Conform", kind="Video")
    seq = schema.ImageSequenceReference(
        target_url_base="master/",
        name_prefix="frame-",
        name_suffix=".exr",
        start_frame=0,
        frame_zero_padding=6,
        rate=fps,
        available_range=span(0, edit.frames, fps),
    )
    for a, b, layers in edit.intervals():
        active = [c.id for c in layers]
        clip = schema.Clip(name="+".join(active), source_range=span(a, b - a, fps))
        clip.media_reference = seq.clone()
        track.append(clip)
    timeline.tracks.append(track)
    stems = sorted({s.stem for s in edit.audio})
    for name in stems:
        track = schema.Track(name=name, kind="Audio")
        clip = schema.Clip(name=name, source_range=span(0, edit.tick(edit.frames), 48000))
        clip.media_reference = schema.ExternalReference(target_url=name + ".wav")
        track.append(clip)
        timeline.tracks.append(track)
    path = str(work / "edit.otio")
    otio.adapters.write_to_file(timeline, path)
    check = otio.adapters.read_from_file(path)
    if len(check.tracks) != 1 + len(stems) or check.tracks[0].duration().value != edit.frames:
        raise ValueError("Incomplete OTIO exchange")
