"""Short, player-specific visual observations in source-video seconds.

A human identifies the instrument and places a marker where the pick contacts
the strings. Local optical flow measures movement relative to the surrounding
guitar. The camera cannot establish pitch, ownership or silence by itself.
"""
from collections import deque
import math

import cv2
import numpy as np


def _number(value, lower, upper):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError("Use a number for each camera marker.") from None
    if not lower <= value <= upper:
        raise ValueError(f"Camera marker value must be between {lower} and {upper}.")
    return value


def _step(before, after, center, radius):
    """Follow the guitar body, measuring independent local movement at the pick."""
    h, w = before.shape
    r = radius
    # Restrict pyramids to a small patch for long recordings with two players.
    x, y = np.rint(center).astype(int)
    left, top = max(0, x-5*r), max(0, y-5*r)
    crop = np.s_[top:y+5*r, left:x+5*r]
    a, b = before[crop], after[crop]
    if min(a.shape) < 4*r:
        return None
    points = cv2.goodFeaturesToTrack(a, 130, .004, max(2, r/4), blockSize=3)
    if points is None:
        return None
    points = points.reshape(-1, 2)
    distances = np.linalg.norm(points + [left, top] - center, axis=1)
    nxt, valid, err = cv2.calcOpticalFlowPyrLK(
        a, b, points, None, winSize=(11, 11), maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 12, .06))
    good = (valid.ravel() == 1) & (err.ravel() < 20)
    outer = (distances > 1.4*r) & (distances < 3.3*r) & good
    if outer.sum() < 6:
        return None
    flow = nxt - points
    background = np.median(flow[outer], axis=0)
    residual = np.linalg.norm(flow-background, axis=1)
    jitter = float(np.median(residual[outer]))
    center = center + background
    if (jitter > .21*r or np.linalg.norm(background) > 1.45*r
            or not (0 <= center[0] < w and 0 <= center[1] < h)):
        return None
    inner = (distances <= r) & good
    speed = None
    if inner.sum() >= 3:
        # Large outlying flows often come from lighting changes or another hand.
        speed = max(0., float(np.percentile(residual[inner], 70)) - 1.2*jitter)
    return center, speed


def _follow(frames, marker, pivot, low, high, fps):
    """Measure a short interval around the click. Reset at each new observation."""
    h, w = frames[pivot].shape
    radius = max(6, round(marker.get("radius", .021)*w))
    for direction, stop in ((-1, low), (1, high)):
        center = np.array([marker["x"]*(w-1), marker["y"]*(h-1)])
        start = pivot
        speeds = []
        for i in range(pivot, stop, direction):
            j = i+direction
            step = _step(frames[i], frames[j], center, radius)
            if step is None:
                break
            center, speed = step
            if speed is not None:
                speeds.append(speed*fps/(radius*30))
            if abs(j-start) < round(.16*fps) and j != stop:
                continue
            if len(speeds) >= 2:
                peak = float(np.percentile(speeds, 80))
                # Absence of visible picking is inconclusive. Explicit hand-away
                # annotations are the only source of zero activity.
                if peak >= .042:
                    amount = min(1., peak/.18)
                    decay = math.exp(-abs(j-pivot)/(fps*2.8))
                    yield dict(time=round(min(start,j)/fps, 4), end=round(max(start,j)/fps, 4),
                               activity=round(.55+.45*amount, 3),
                               activityConfidence=round((.24+.44*amount)*decay, 3),
                               source="optical flow")
            start, speeds = j, []


def _merge(parts):
    """Split overlapping observations, preferring explicit labels over motion."""
    edges = sorted({p[k] for p in parts for k in ("time", "end")})
    ordered = sorted(parts, key=lambda p: p["time"], reverse=True)
    result, current = [], []
    for start, stop in zip(edges, edges[1:]):
        current = [p for p in current if p["end"] > start]
        while ordered and ordered[-1]["time"] <= start:
            current.append(ordered.pop())
        if not current:
            continue
        row = dict(time=start, end=stop)
        sources = []
        for key in ("activity", "fret"):
            available = [p for p in current if p.get(key) is not None]
            field = key+"Confidence"
            best = max(available, key=lambda p: (p["source"] != "optical flow", p[field]), default={})
            row[key], row[field] = best.get(key), best.get(field, 0.)
            if best and best["source"] not in sources:
                sources.append(best["source"])
        row["source"] = " + ".join(sources)
        if sources:
            result.append(row)
    return result


def player_guides(path, anchors=None, progress=None):
    """Build player-specific hints from manual ranges or normalized pick markers.

    anchors maps each player id to a list of dictionaries. An x/y pair in [0,1]
    marks the picking point at time. The optional radius is a fraction of width.
    An activity or fret with time and end labels that exact interval. A fret at
    a single instant is a rough physical hand position valid for ±0.4 seconds.
    Unknown values are null and omitted intervals provide no evidence.
    """
    players = {key: [] for key in (anchors or {})}
    tasks = []
    result = dict(players=players, version=1)
    for name, entries in (anchors or {}).items():
        markers = []
        for item in entries:
            time = _number(item.get("time"), 0, 86400)
            if "x" in item or "y" in item:
                markers.append(dict(time=time, x=_number(item.get("x"), 0, 1),
                                    y=_number(item.get("y"), 0, 1),
                                    radius=_number(item.get("radius", .021), .005, .16)))
            if item.get("activity") is None and item.get("fret") is None:
                continue
            start = time if "end" in item else max(0., time-.4)
            end = _number(item.get("end", time+.4), time, 86400)
            if end <= time:
                raise ValueError("End each camera observation after its start.")
            row = dict(time=round(start, 4), end=round(end, 4), source="manual observation")
            for key, limit, default in (("activity", 1, .9), ("fret", 24, .62)):
                if item.get(key) is not None:
                    row[key] = _number(item[key], 0, limit)
                    row[key+"Confidence"] = _number(item.get(key+"Confidence", default), 0, 1)
            players[name].append(row)
        markers.sort(key=lambda m: m["time"])
        for i, marker in enumerate(markers):
            t = marker["time"]
            start = max(0., t-2.35, (t+markers[i-1]["time"])/2 if i else 0.)
            stop = min(t+2.35, (t+markers[i+1]["time"])/2 if i+1 < len(markers) else t+2.35)
            tasks.append((stop, start, name, marker))
    if tasks:
        capture = cv2.VideoCapture(str(path))
        try:
            fps = capture.get(cv2.CAP_PROP_FPS)
            count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
            if not 1 <= fps <= 240 or not count:
                raise ValueError("Choose a readable video to track the picking hand.")
            result["duration"] = round(count/fps, 4)
            frames = {}
            order = deque()
            position = -1
            for index, (end, start, name, marker) in enumerate(sorted(tasks, key=lambda t: t[0])):
                if progress:
                    progress(index/len(tasks), "Checking picking motion")
                pivot = round(marker["time"]*fps)
                low, high = round(start*fps), min(count-1, round(end*fps))
                if pivot >= count:
                    continue
                # Keep a rolling window even when the other player has an
                # overlapping marker. Skip long gaps with no observations.
                earliest = max(0, high-math.ceil(4.8*fps))
                if position + 60 < earliest and capture.set(cv2.CAP_PROP_POS_FRAMES, earliest):
                    position = earliest-1
                while order and order[0] < earliest:
                    del frames[order.popleft()]
                while position < high:
                    position += 1
                    ok, frame = capture.read()
                    if not ok:
                        raise ValueError("The video ended during picking-hand tracking.")
                    if position < earliest:
                        continue
                    ratio = min(1., 640/frame.shape[1], 720/frame.shape[0])
                    if ratio < 1:
                        frame = cv2.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
                    frames[position] = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    order.append(position)
                players[name].extend(_follow(frames, marker, pivot, low, high, fps))
        finally:
            capture.release()
    for key, rows in players.items():
        players[key] = _merge(rows)
    if progress:
        progress(1., "Player guidance ready")
    return result
