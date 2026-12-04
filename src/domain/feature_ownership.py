"""Attribute only positive geometry surviving all later clear operations.

Final copper intersection alone is insufficient: a cleared area can be painted
again by another net, and must not resurrect the old positive object's identity.
"""
from shapely import from_wkb
from shapely.geometry import GeometryCollection


def surviving_features(film, predicate=None):
    final=from_wkb(film["geometry_wkb"])
    cleared=GeometryCollection()
    for record in reversed(film.get("records",[])):
        if not record.get("geometry_wkb"):
            continue
        # Filtering applies ONLY to positive observations. Every later clear
        # still participates, so skipping anonymous artwork cannot resurrect a
        # named pad that was cleared and repainted by another object/net.
        if record.get("polarity") == "P" and predicate is not None and not predicate(record):
            continue
        shape=from_wkb(record["geometry_wkb"])
        if record.get("polarity")=="N":
            cleared=cleared.union(shape)
        elif record.get("polarity")=="P":
            visible=shape.intersection(final)
            if not cleared.is_empty:
                visible=visible.difference(cleared)
            if not visible.is_empty:
                yield record,visible
