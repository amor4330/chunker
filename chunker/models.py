from enum import StrEnum

from pydantic import BaseModel


class ChunkingType(StrEnum):
    OVERLAP = "overlap"
    PATTERN = "pattern"


class OverlapBasis(StrEnum):
    LENGTH = "length"
    PAGE = "page"


class SizeUnit(StrEnum):
    CHARS = "chars"
    TOKENS = "tokens"
    TIKTOKEN = "tiktoken"


class ImageMeta(BaseModel):
    """Per-chunk image metadata for downstream multimodal LLM calls."""

    src: str
    path: str
    media_type: str


class Chunk(BaseModel):
    file_name: str = ""
    title: str = ""
    sub_title: str = ""
    third_title: str = ""
    content: str
    images: list[ImageMeta] = []
