"""Opt-in v3 acceptance; independent failures retain evidence, control failures stop.

fixed (16 calls) then heldout (4 calls) share one explicitly authorized window.
The separate repair reserve (20) is not consumed by either phase or retried here.
Business remains gated by independent approval of every relevant case.
"""
from coverage48_authorized import main

if __name__ == '__main__':
    main(seams51=True)
