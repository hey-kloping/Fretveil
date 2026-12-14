"""Guitar bend notation shared by print and video exports."""


def tone(semitones):
    """A quarter-tone is half a semitone. Guitar bend labels use whole tones."""
    quarters = round(semitones*2)
    if abs(quarters-2*semitones) > 1e-6 or quarters < 0:
        raise ValueError(f"Invalid bend amount {semitones}")
    if quarters == 4:
        return "full"
    whole, part = divmod(quarters, 4)
    return (str(whole) if whole else "") + ("", "¼", "½", "¾")[part]


def targets(curve):
    """Keep held pitches and direction changes, omitting transient samples."""
    groups = []
    for pos, value in curve:
        if groups and value == groups[-1][0]:
            groups[-1][2] = pos
        else:
            groups.append([value, pos, pos])
    return [(v, begin, end) for i, (v, begin, end) in enumerate(groups)
            if begin != end or i in (0, len(groups)-1)
            or (groups[i-1][0]-v)*(groups[i+1][0]-v) > 0]


def phases(curve):
    return [(v, end-begin) for v, begin, end in targets(curve)]


def page_phases(curve, start=0, stop=60):
    """Assign each arrow to the page where its motion starts, once.

    If a page turns midway through a bend, resume at its intended target.
    The time axis here is the note's normalized 0–60 span.
    """
    levels = targets(curve)
    visible = [levels[0]]
    for previous, current in zip(levels, levels[1:]):
        if previous[2] < start:
            visible = [current]
        elif previous[2] < stop:
            visible.append(current)
    return [(v, max(0, min(stop, end)-max(start, begin)))
            for v, begin, end in visible]
