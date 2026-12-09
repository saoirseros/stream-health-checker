"""Parse the HLS tags needed by the stream health checker."""

from dataclasses import dataclass, field


class PlaylistParseError(ValueError):
    """Raised when playlist text is malformed."""


@dataclass(frozen=True)
class Variant:
    uri: str
    bandwidth: int
    resolution: str | None
    codecs: str | None


@dataclass(frozen=True)
class Segment:
    uri: str
    duration: float


@dataclass
class Playlist:
    variants: list[Variant] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    target_duration: float | None = None
    media_sequence: int = 0
    end_list: bool = False

    @property
    def kind(self) -> str:
        """Return whether this is a master or media playlist."""
        return "master" if self.variants else "media"


def _parse_attributes(value: str) -> dict[str, str]:
    """Split attributes on commas outside quoted values."""
    parts: list[str] = []
    quoted = False
    start = 0
    for index, character in enumerate(value):
        if character == '"':
            quoted = not quoted
        elif character == "," and not quoted:
            parts.append(value[start:index])
            start = index + 1
    if quoted:
        raise PlaylistParseError("unterminated quoted attribute")
    parts.append(value[start:])
    attributes = {}
    for part in parts:
        key, separator, item = part.partition("=")
        if not separator:
            raise PlaylistParseError(f"invalid attribute: {part.strip()}")
        attributes[key.strip()] = item.strip().strip('"')
    return attributes


def parse_playlist(text: str) -> Playlist:
    """Parse master variants or media segment metadata from playlist text."""
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise PlaylistParseError("playlist must begin with #EXTM3U")

    playlist = Playlist()
    pending_variant: dict[str, str] | None = None
    pending_duration: float | None = None
    for line in lines[1:]:
        if line.startswith("#EXT-X-STREAM-INF:"):
            if pending_variant is not None or playlist.segments:
                raise PlaylistParseError("inconsistent master playlist")
            pending_variant = _parse_attributes(line.split(":", 1)[1])
        elif line.startswith("#EXTINF:"):
            if pending_variant is not None or pending_duration is not None:
                raise PlaylistParseError("inconsistent media playlist")
            try:
                pending_duration = float(line.split(":", 1)[1].split(",", 1)[0])
            except ValueError as error:
                raise PlaylistParseError("invalid segment duration") from error
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            try:
                playlist.target_duration = float(line.split(":", 1)[1])
            except ValueError as error:
                raise PlaylistParseError("invalid target duration") from error
        elif line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                playlist.media_sequence = int(line.split(":", 1)[1])
            except ValueError as error:
                raise PlaylistParseError("invalid media sequence") from error
        elif line == "#EXT-X-ENDLIST":
            playlist.end_list = True
        elif line.startswith("#"):
            continue
        elif pending_variant is not None:
            try:
                bandwidth = int(pending_variant["BANDWIDTH"])
            except (KeyError, ValueError) as error:
                raise PlaylistParseError("variant requires a valid BANDWIDTH") from error
            playlist.variants.append(Variant(line, bandwidth, pending_variant.get("RESOLUTION"), pending_variant.get("CODECS")))
            pending_variant = None
        elif pending_duration is not None:
            playlist.segments.append(Segment(line, pending_duration))
            pending_duration = None
        else:
            raise PlaylistParseError(f"URI without a preceding stream or segment tag: {line}")

    if pending_variant is not None:
        raise PlaylistParseError("variant is missing its URI")
    if pending_duration is not None:
        raise PlaylistParseError("segment is missing its URI")
    return playlist
