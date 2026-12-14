"""Check the fretboard geometry at multiple points throughout a recording.

A set of parallel strings proposes a neck. A separate test rectifies the strip
and fits the progression of the fret-wire spacings, allowing for perspective
and occlusion. This second step helps reject shelves, subtitles and tab grids.
"""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
import math

import cv2
import numpy as np
from scipy.signal import find_peaks


@dataclass
class _Strip:
    center: np.ndarray
    axis: np.ndarray
    normal: np.ndarray
    width: float
    radius: int

    def rectify(self, image, shear, depth):
        cross = self.normal + self.axis * shear
        origin = self.center - self.axis * self.radius - cross * depth
        return cv2.warpAffine(
            image, np.column_stack([self.axis, cross, origin]), (2*self.radius, 2*depth),
            flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        )


def _views(gray: np.ndarray) -> Iterator[tuple[_Strip, bool]]:
    """Try a second, wider band only if ordinary views were inconclusive."""
    dim = max(gray.shape)
    lines = cv2.HoughLinesP(
        cv2.Canny(gray, 45, 105), 1, np.pi/360, 34,
        minLineLength=max(60, .13*dim), maxLineGap=max(13, int(.018*dim)),
    )
    if lines is None:
        return
    lines = lines[:, 0, :].astype(np.float32)
    for close in (False, True):
        for i, strip in enumerate(_strips(lines, dim, close)):
            if i >= (4 if close else 8):
                break
            yield strip, close


def _strips(lines, dim, close):
    """Group line segments with similar orientation and perpendicular offset."""
    band = .24 if close else .07
    diff = lines[:, 2:] - lines[:, :2]
    lengths = np.linalg.norm(diff, axis=1)
    top = np.argsort(-lengths)[:100]
    lengths = lengths[top]
    centers = (lines[top, 2:] + lines[top, :2]) / 2
    unit = diff[top] / lengths[:, None]
    used = np.zeros(len(top), dtype=bool)
    for i in range(min(len(top), 60)):
        if used[i]:
            continue
        u = unit[i]
        offset = (centers - centers[i]) @ [-u[1], u[0]]
        same = (abs(unit @ u) > .997) & (abs(offset) < band*dim)
        if same.sum() < (5 if close else 3):
            continue
        used |= same
        axis = (diff[top[same]] * np.sign(unit[same] @ u)[:, None]).sum(axis=0)
        axis /= np.linalg.norm(axis)
        normal = np.array([-axis[1], axis[0]])
        points = centers[same]
        lo, hi = np.percentile(points @ normal, [5, 95])
        left = min(points @ axis - lengths[same]/2)
        right = max(points @ axis + lengths[same]/2)
        if hi-lo < (dim*.075 if close else 12) or right-left < max((1.9 if close else 2.9)*(hi-lo), .2*dim):
            continue
        center = axis * (left+right)/2 + normal * (hi+lo)/2
        yield _Strip(center, axis, normal, hi-lo, int(.58*(right-left)))


def _profile(gray, strip):
    """Find the shear with the strongest coherent vertical ridges in the strip."""
    depth = max(6, int(.34*strip.width))
    best, slope, response = -1, 0, None
    for shear in (0, -.05, .05, -.1, .1, -.16, .16, -.24, .24, -.33, .33, -.45, .45):
        image = strip.rectify(gray, shear, depth).astype(np.float32)
        high = image - cv2.GaussianBlur(image, (11, 1), 1.9)
        mean = high.mean(axis=0)
        ridge = np.sign(mean) * np.maximum(0, abs(mean) - .35*high.std(axis=0))
        strength = np.square(np.minimum(50, abs(ridge))).sum()
        if strength > best:
            best, slope, response = strength, shear, ridge
    return slope, response


# At normal incidence the exponent is log(2)/12. A different viewing angle
# stretches the first few intervals or compresses them. Test both orientations
# independently, since right- and left-handed guitars have opposite tapers.
_CURVES = np.array([.036, .042, .048, .054, .06, .066, .072, .08, .09, .1, .11])
_FRETS = np.arange(-13, 19)
_MODELS = np.expm1(-_CURVES[:, None]*_FRETS) / np.expm1(-_CURVES[:, None]*4)


@dataclass
class _Fit:
    score: float
    interval: float
    strength: float
    exponent: float
    # Pixel positions in rectified, nut-to-bridge order.
    wires: np.ndarray


def _fit(profile, width, *, close=False):
    """Fit an exponential grid using pairs of observed peaks four frets apart."""
    peaks, _ = find_peaks(profile, height=2.2, distance=max(5, .12*width))
    if len(peaks) < (6 if close else 8):
        return None
    if len(peaks) > 30:
        peaks = np.sort(peaks[np.argsort(-profile[peaks])[:30]])
    # Precompute the closest observed wire for every pixel on this axis.
    nearest = peaks[np.argmin(abs(np.arange(len(profile))[:, None] - peaks), axis=1)]
    a, b = np.triu_indices(len(peaks), 3)
    span = peaks[b]-peaks[a]
    match = (b-a <= 8) & (span > max(26, .67*width)) & (span < 4.5*width)
    if not match.any():
        return None
    start = peaks[a[match], None, None]
    pred = start + span[match, None, None]*_MODELS
    step = np.gradient(pred, axis=-1)
    actual = nearest[np.clip(np.rint(pred).astype(int), 0, len(nearest)-1)]
    err = abs(pred-actual)/step
    hits = (err < .10) & (step > max(5.5, .13*width)) & (step < 1.5*width)
    # Reward consecutive visible frets but allow the hand to cover part of the neck.
    scores = ((1 - (err/.16)**2)*hits).sum(axis=-1)
    streak = np.zeros_like(scores, dtype=np.int32)
    run = 0
    for i in range(hits.shape[-1]):
        run = (run+1)*hits[..., i]
        streak = np.maximum(streak, run)
    scores += streak*.65
    k = np.unravel_index(scores.argmax(), scores.shape)
    if scores[k] < (9 if close else 12) or streak[k] < 6:
        return None
    # Discard isolated hits on the body, headstock or surrounding objects.
    idx = np.flatnonzero(hits[k])
    groups = np.split(idx, np.flatnonzero(np.diff(idx) > 4)+1)
    idx = max(groups, key=len)
    if len(idx) < (6 if close else 8):
        return None
    # A tuning post can line up with the predicted grid several frets before
    # the nut. Start calibration at a pair of consecutive wires.
    pairs = np.flatnonzero(np.diff(idx) == 1)
    if len(pairs) < 5:
        return None
    idx = idx[pairs[0]:pairs[-1]+2]
    observed = actual[k][idx]
    gaps = np.diff(observed)/np.diff(idx)
    if np.mean(gaps[-2:]) > .90*np.mean(gaps[:2]):
        return None
    if close:
        # A tight crop contains fewer wires. Only accept a continuous run of
        # sharply resolved, contracting gaps, with no missing intermediate wire.
        if (streak[k] < len(idx) or np.mean(err[k][idx]) > .037
                or np.median(profile[observed]) < 6 or np.mean(gaps) < 22):
            return None
    # Reject perfectly uniform grids that happen to match by skipping lines.
    seq = peaks[(peaks >= observed[0]) & (peaks <= observed[-1])]
    spacings = np.diff(seq)
    median = np.median(spacings)
    if np.median(abs(spacings-median)) < .035*median:
        return None
    score = float(scores[k] - (hits[k].sum()-len(idx)))
    return _Fit(score, float(np.median(gaps)), float(np.median(profile[observed])),
                _CURVES[k[1]], pred[k][idx[0]:idx[-1]+1])


def _pale_hint(frame, strip, slope, direction, fit):
    """Find a lower-edge hand against a bright, warm wood neck."""
    depth = round(strip.width)
    roi = strip.rectify(frame, slope, depth)[:, ::direction]
    y, cr, cb = cv2.split(cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb))
    first, last = fit.wires[0], fit.wires[-1]
    interior = slice(round(.75*depth), round(1.25*depth))
    region = slice(max(0, int(first)), int(last))
    chroma = np.median(cb[interior, region])
    if chroma > 114 or fit.exponent < .04:
        return None

    # A nut is often a bright narrow stripe between the headstock and the
    # brighter neck. Search near extrapolated wire positions. The visible
    # wire count bounds the search, allowing for 19-24 frets and some
    # missing end wires at the bridge.
    scale = (fit.wires[1]-first) / -np.expm1(-fit.exponent)
    light = np.median(y[interior], axis=0)
    candidates = []
    for shift in range(max(-1, 19-len(fit.wires)), min(10, 26-len(fit.wires))):
        x = first-scale*np.expm1(fit.exponent*shift)
        step = scale*fit.exponent*np.exp(fit.exponent*shift)
        r = max(3, round(.38*step))
        center = round(x)
        if center < 2*r or center+2*r >= len(light):
            continue
        left = np.median(light[center-2*r:center-r])
        right = np.median(light[center+r:center+2*r])
        bright = light[center-r:center+r].max()
        # Avoid mistaking a fingertip for the nut.
        if np.median(cb[interior, center+r:center+2*r]) > chroma+5:
            continue
        strength = right - left + .35*(bright-left)
        candidates.append((strength, shift))
    if not candidates:
        return None
    strength, shift = max(candidates)
    if strength < 22:
        return None

    # A strip encompassing much more than the width of a usual guitar
    # neck often includes the player's forearm in the background.
    if depth > 1.8*scale*fit.exponent*np.exp(fit.exponent*shift):
        return None

    # Instead of requiring skin to be lighter than the wood, use its hue
    # shift and require the patch to cross from the neck to its outer edge.
    pixels = ((cr >= 129) & (cb > max(104, chroma+8)) & (cr.astype(float)+cb > 235)
              & (y > 72) & (y < 245))
    opened = cv2.morphologyEx(pixels.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    inner = opened[round(1.15*depth):round(1.48*depth)].mean(axis=0)
    outer = opened[round(1.48*depth):round(1.85*depth)].mean(axis=0)
    mask = np.minimum(inner, outer)
    axis = np.arange(len(mask))
    left = first-scale*np.expm1(fit.exponent*(min(8,26-len(fit.wires))-.7))
    right = min(last, first-scale*np.expm1(fit.exponent*(shift-20)))
    mask *= (axis > left) & (axis < right)
    density = np.convolve(mask, np.ones(round(.75*depth)), mode="same")
    if density.max() < .20*depth:
        return None
    distance = abs(axis-np.argmax(density))
    if np.any((distance > 2.3*depth) & (density > .55*density.max())):
        return None
    weights = mask*(distance < 1.65*depth)
    x = np.average(axis, weights=weights)
    fret = shift - math.log1p(-(x-first)/scale)/fit.exponent + .5
    return round(float(fret), 1) if 1 <= fret <= 20 else None


def _hand_hint(frame, strip, slope, direction, fit, profile):
    """Estimate hand region only on long, reliably calibrated fretboards."""
    wires = fit.wires
    if len(wires) < 15 or fit.exponent > .08 or fit.score < 20:
        return None
    # Extrapolate back to the nut. The first few wires may have failed the
    # strict curve fit, so look for reinforcement at a wider tolerance.
    first = wires[0]
    step = (wires[1]-first) / -np.expm1(-fit.exponent)
    peaks, _ = find_peaks(profile, height=max(4, fit.strength*.3), distance=8)
    shift = 1
    previous = 0
    for i in range(1, 9):
        x = first - step*np.expm1(fit.exponent*i)
        if x < 0:
            break
        if len(peaks) and min(abs(peaks-x)) < .30*step*fit.exponent*np.exp(fit.exponent*i):
            if previous == i-1 or i == shift:
                shift = i+1
            previous = i
    # Exclude the headstock, pickups and sound hole. Score skin-coloured
    # regions that extend onto the strings, with a preference for the lower edge.
    depth = int(.60*strip.width)
    roi = strip.rectify(frame, slope, depth)[:, ::direction]
    y, cr, cb = cv2.split(cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb))
    baseline = np.median(y[:, max(0, int(first)):int(wires[-1])])
    if baseline > 115:
        return _pale_hint(frame, strip, slope, direction, fit)
    skin = ((cr > 137) & (cb < 130) & (y > baseline+18) & (y < 240)
            & (cr.astype(float) + .8*cb > 225))
    opened = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, np.ones((4, 3), np.uint8))
    mask = opened[depth:].mean(axis=0)
    axis = np.arange(len(mask))
    left = first-step*np.expm1(fit.exponent*(shift-1.2))
    right = min(wires[-1], first-step*np.expm1(fit.exponent*(shift-20)))
    region = (axis > left) & (axis < right)
    density = np.convolve(mask*region, np.ones(max(4, int(.55*strip.width))), mode="same")
    if density.max() < .06*strip.width:
        return None
    weights = mask*region*(abs(axis-np.argmax(density)) < 1.7*strip.width)
    x = np.average(axis, weights=weights)
    fret = shift - math.log1p(-(x-first)/step)/fit.exponent + .5
    return round(max(1., float(fret)), 1)


def _string_evidence(gray, strip, slope, direction, fit):
    """Check for coherent edges along the strings, independent of the frets."""
    roi = strip.rectify(gray, slope, int(.5*strip.width))[:, ::direction]
    lo = max(0, int(fit.wires[0]))
    hi = int(fit.wires[-1])
    gradient = cv2.Sobel(roi[:, lo:hi], cv2.CV_32F, 0, 1, ksize=3)
    # On strings, most gradients at a given height point the same way.
    # On textured backgrounds they cancel out. Demand stronger evidence for
    # low-contrast fret wires where chance alignments are more common.
    threshold = .40 if fit.strength < 6 and fit.score < 20 else .20
    return abs(gradient.mean(axis=1)).mean() > threshold*abs(gradient).mean()


def _check_frame(frame):
    if max(frame.shape[:2]) > 1200:
        ratio = 1200/max(frame.shape[:2])
        frame = cv2.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if np.percentile(gray[::4, ::4], 97) < 22:
        return "dark", None
    if cv2.Laplacian(gray, cv2.CV_32F).var() < 6:
        return "soft", None
    reason = "absent"
    best = None
    for strip, close in _views(gray):
        if close and best:
            break
        slope, profile = _profile(gray, strip)
        # Some maple necks have dark fret shadows instead of bright highlights.
        for signed in (profile, -profile):
            for direction in (1, -1):
                fit = _fit(signed[::direction], strip.width, close=close)
                if not fit or (fit.score < 15 and not close):
                    continue
                if close and np.ptp(fit.wires) < .26*max(gray.shape):
                    continue
                if strip.width < 17 or fit.interval < 8 or np.ptp(fit.wires) < .105*max(gray.shape):
                    reason = "small"
                    continue
                if (best is None or best[0].score < fit.score) and _string_evidence(
                        gray, strip, slope, direction, fit):
                    best = fit, strip, slope, direction, signed[::direction]
        if best and best[0].score > 22:
            break
    if best:
        fit, strip, slope, direction, directed = best
        return "clear", _hand_hint(frame, strip, slope, direction, fit, directed)
    return reason, None


def inspect_video(path: str, *, progress: Callable[[float, str], None], allow_partial=False) -> dict:
    """Sample the entire video, tolerating occasional cutaways and camera blur."""
    capture = cv2.VideoCapture(str(path))
    samples, detected, hints = 0, 0, []
    problems = {"dark": 0, "soft": 0, "small": 0, "absent": 0}
    try:
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not capture.isOpened() or not (1 <= frames < 1e9 and 0 < fps < 1e4):
            raise ValueError("No readable video track. Export a video with a visible guitar neck.")
        count = min(int(frames), 480, max(8, math.ceil(1.6*frames/fps)))
        previous = -1
        for i in range(count):
            target = int((i+.5)*frames/count)
            if target-previous > 42:
                if not capture.set(cv2.CAP_PROP_POS_FRAMES, target):
                    raise ValueError("The video cannot be sampled reliably. Re-export the clip as H.264 MP4.")
            else:
                for _ in range(target-previous-1):
                    capture.grab()
            ok, frame = capture.read()
            previous = target
            if ok:
                samples += 1
                state, hint = _check_frame(frame)
                if state == "clear":
                    detected += 1
                    if hint is not None:
                        hints.append((round(target/fps, 3), hint))
                else:
                    problems[state] += 1
            progress((i+1)/count, "Checking fretboard visibility")
    finally:
        capture.release()
    if samples < count*.65:
        raise ValueError("Too few readable video frames. Re-export the clip as H.264 MP4.")
    coverage = detected/samples
    if coverage < .5 and not (allow_partial and hints):
        if problems["dark"] > .4*samples:
            raise ValueError("The image is too dark to distinguish the frets. Light the neck from the front.")
        if problems["soft"] > .4*samples:
            raise ValueError("Too little detail to resolve the frets. Refocus on the neck and steady the camera.")
        if problems["small"] > .25*samples:
            raise ValueError("The fretboard is too small to read. Move closer or crop around the guitar neck.")
        if detected:
            raise ValueError(f"Frets were clear in only {detected} of {samples} frames checked. "
                             "Trim cutaways or keep the neck in focus throughout the take.")
        raise ValueError("No clear fretboard found. Show the strings and at least six frets "
                         "in focus, with the neck filling more of the frame.")
    # Omit a single implausible jump between two consistent observations.
    # The audio model can still choose any position in these gaps.
    outliers = set()
    for i in range(1, len(hints)-1):
        t0, before = hints[i-1]
        _, current = hints[i]
        t1, after = hints[i+1]
        if (t1-t0 <= 2 and abs(before-after) < 2
                and min(abs(current-before), abs(current-after)) >= 6):
            outliers.add(i)
    return dict(coverage=round(coverage, 3), samples=samples, detected=detected,
                hints=[item for i, item in enumerate(hints) if i not in outliers])
