"""Shared concrete types for display geometry and generated lookup programs."""

from collections.abc import Sequence

type Point = tuple[float, float]
type Contour = Sequence[Point]
type Paths = Sequence[Contour]
type VideoPaths = Sequence[Sequence[tuple[float, ...]]]
type Layer = tuple[str, int]
type Layers = list[Layer]
type FrameData = dict[str, list[Contour]]
type LookupStep = tuple[int, int]
type LookupSteps = list[LookupStep]
type LookupActions = list[int]
type LookupTable = int
type GlyphMap = dict[int, str]
type Segment = tuple[float, float] | tuple[float, float, float, float]
type VectorContour = list[Segment]
type VectorPaths = list[VectorContour]
type Delta = tuple[float, float]
type VariationTerms = tuple[dict[str, tuple[float, float, float]], int]
