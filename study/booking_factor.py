"""Randomized client-specific timeouts. The label identifies the shortened client."""
import random

ARMS=("neither","security","preserve","both")
LANES="abcd"


def assign(run,phase,block,lane):
    if phase not in ("early","late") or block not in tuple("123456") or lane not in LANES or len(lane)!=1:
        raise ValueError("Unknown factor assignment")
    variants=list(ARMS)
    random.Random(f"{run}/{phase}/{block}/factor").shuffle(variants)
    return variants[LANES.index(lane)]


def limits(arm,short):
    if arm not in ARMS or not 0<short<2000:
        raise ValueError("Invalid timeout combination")
    return {"ts-"+service+"-service":short if arm in (service,"both") else 2000
            for service in ("security","preserve")}
