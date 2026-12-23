from routing.services.spatial import CandidateStation

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


def station(opis_id: int, mile_marker: float, price: float) -> CandidateStation:
    return CandidateStation(
        opis_id=opis_id,
        name=f"Station {opis_id}",
        address="",
        city="Town",
        state="TX",
        retail_price=price,
        lat=0.0,
        lng=0.0,
        mile_marker=mile_marker,
        off_route_miles=0.0,
    )
