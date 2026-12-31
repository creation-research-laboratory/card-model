"""
Shared drawing helpers for the artifacts that plot reconstructed positions.

Geometry and unit conversion only -- no data loading, no model, no opinion
about what a page says.  `analysis/ammonoid_burial/build.py` and
`analysis/sauropodomorph_dispersal/build.py` both draw occurrences on
`card.paleocoastlines/1` slices, and before this existed the second would
have been a copy of the first's projection code.

The proboscidean artifact deliberately does not use this: it draws modern
coordinates on a meridian-shifted frame, which is a different projection for
a different reason (keeping Beringia whole), and folding the two together
would make one of them harder to read.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

#: `card` carries every age in years, whatever unit the source file was
#: written in -- `OccurrenceDataset.unit` records the file's unit, not the
#: data's.  Geology quotes Ma, so everything crossing that line goes through
#: here.  Printing a secular age straight out of `card` beside "Ma" is wrong
#: by a factor of a million, and an early ammonoid build did exactly that:
#: every step drew the oldest coastline, because 66,930,000 compared against
#: a list of slice ages like 419.2 always picks the largest.
def to_ma(secular_years: float) -> float:
    return secular_years / 1e6


def project(lat: float, lng: float, view: Dict[str, float],
            scale: float) -> Tuple[float, float]:
    """Degrees to pixels in the drawn frame, y increasing downward."""
    return ((lng - view["west"]) * scale, (view["north"] - lat) * scale)


def split_at_antimeridian(
        ring: Sequence[Sequence[float]]) -> List[List[List[float]]]:
    """Cut a ring wherever it jumps the antimeridian.

    A reconstructed polygon that straddles 180 degrees arrives with a pair of
    adjacent vertices about 360 degrees apart.  Drawn as given it would
    stripe the whole map, so the ring is cut into pieces that each stay on
    one side.

    The ring is closed, so one that crosses an even number of times leaves a
    first and a last piece that are really one piece either side of the start
    vertex; those are rejoined, which is why this returns a list.
    """
    pieces: List[List[List[float]]] = [[]]
    previous: Optional[float] = None
    for point in ring:
        x = float(point[0])
        if previous is not None and abs(x - previous) > 180.0:
            pieces.append([])
        pieces[-1].append([x, float(point[1])])
        previous = x
    if len(pieces) > 1 and previous is not None:
        first_x = pieces[0][0][0]
        if abs(first_x - previous) <= 180.0:
            pieces[0] = pieces.pop() + pieces[0]
    out: List[List[List[float]]] = []
    for piece in pieces:
        # A closed ring repeats its first vertex, and the rejoin above can
        # put that repeat in the middle of a piece.
        trimmed = [point for i, point in enumerate(piece)
                   if i == 0 or point != piece[i - 1]]
        if len(trimmed) > 1:
            out.append(trimmed)
    return out


def coast_paths(rings: Sequence[Sequence[Sequence[float]]],
                view: Dict[str, float], scale: float) -> List[str]:
    """One SVG path string per drawable piece of coastline."""
    paths: List[str] = []
    for ring in rings:
        for piece in split_at_antimeridian(ring):
            points = []
            for lng, lat in piece:
                x, y = project(lat, lng, view, scale)
                points.append(f"{x:.1f} {y:.1f}")
            paths.append("M" + "L".join(points) + "Z")
    return paths


def nearest_slice(coastlines: Dict[str, Any], secular_ma: float) -> int:
    """Index of the coastline slice closest in age to an instant.

    An animation has far more steps than there are slices, so each step is
    drawn on the nearest one.  A page using this must show the slice's own
    age beside the step's, so the gap is visible rather than implied away.
    """
    ages = [float(s["age"]) for s in coastlines["slices"]]
    return min(range(len(ages)), key=lambda i: abs(ages[i] - secular_ma))


def period_for(secular_ma: float,
               periods: Sequence[Tuple[str, float, float]]) -> Optional[str]:
    """The geologic period a secular age falls in, given (name, base, top).

    A boundary age belongs to the **older** period, which is the opposite of
    the convention the proboscidean artifact uses for epochs.  The reason is
    specific to these pages: under the K/Pg calibration the Flood's end *is*
    66.0 Ma and `card.ranges` snaps instants within `BOUNDARY_RTOL` of it to
    exactly that, so the busiest instant on the page carries that age.
    Calling it Paleogene would file the last Cretaceous animals in the
    Cenozoic.  These are burial ages approached from below, so the older unit
    is the right side of the line.
    """
    for name, base, top in periods:
        if top <= secular_ma <= base:
            return name
    return None
