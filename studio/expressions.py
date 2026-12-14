"""Continuous pitch evidence for bends and vibrato in a single guitar stem."""
import numpy as np
from scipy.fft import rfft
from scipy import ndimage
from .transcribe import _decode, RATE


def contour(samples, times, lo=44., hi=92.):
    """Estimate the dominant harmonic series and fraction of energy explained.

    Hann-window harmonic energy, with pitch refined around the best harmonic
    template. Work in small batches so memory doesn't scale with clip length.
    """
    length, size = 880, 4096
    hz = RATE / size
    grid = np.arange(lo,hi+.05,.1)
    partials = np.arange(1,10)
    tones = 440 * 2 ** ((grid[:,None]-69)/12) * partials
    bins = np.rint(tones/hz).astype(int)
    valid = bins < size//2
    bins = np.clip(bins,0,size//2)
    weights = valid * np.array([1.,.85,.78,.72,.68,.63,.6,.56,.52])
    window = np.hanning(length).astype('f')
    out = np.empty((len(times),4))
    for first in range(0,len(times),256):
        t = times[first:first+256]
        idx = np.rint(t[:,None]*RATE).astype(int)+np.arange(length)-length//2
        audio = samples[idx.clip(0,len(samples)-1)]
        powers = abs(rfft(audio*window,n=size,axis=1))**2
        energy = powers.sum(axis=1) + 1e-12
        partial = powers[:,bins]
        score = (partial*weights.astype('f')).sum(axis=2)
        # Satellites of a strong distorted pitch must not win as subharmonics.
        score *= .80 + .20*np.minimum(1., partial[:,:,:2].sum(axis=2)/(energy[:,None]*.023))
        k = score.argmax(axis=1)
        ids = np.arange(len(k))
        central = bins[k]
        local = (central[:,:,None] + np.arange(-3,4)).clip(1,size//2-1)
        amps = powers[ids[:,None,None],local]
        b = central + amps.argmax(axis=2)-3
        b = b.clip(1,size//2-1)
        left,top,right = [powers[ids[:,None],b+j] for j in (-1,0,1)]
        delta = .5*(right-left)/np.maximum(1e-15,2*top-left-right)
        freq = hz*(b+np.clip(delta,-.5,.5))
        err = 12*np.log2(freq/tones[k])
        valid_peak = (abs(err)<.6) & valid[k]
        w = valid_peak * top * np.sqrt(partials)
        correction = (err*w).sum(axis=1)/(1.e-12+w.sum(axis=1))
        q = (partial[ids,k]*valid[k]).sum(axis=1)*(1.5*size/length)/energy
        out[first:first+len(t)] = np.column_stack((grid[k]+correction, q.clip(0,1),
            20*np.log10(audio.std(axis=1)+1e-8), 10*np.log10(powers[:,900:].sum(axis=1)+1.e-9)))
    return out


def _shape(path, base, allow_vibrato=True):
    """Fit an isolated guitar pitch. Exclude steps, noisy reattacks and chords."""
    from scipy.signal import find_peaks
    raw, quality, db, treble = path.T
    good = ((quality > .56) & (db > max(-60., np.percentile(db,75)-23))
            & (raw > base-.85) & (raw < base+3.7))
    if good.mean() < .87 or not good[:6].any() or not good[-6:].any():
        return
    ix = np.flatnonzero(good)
    if np.diff(ix).max() > 5:
        return
    curve = np.interp(np.arange(len(raw)),ix,raw[ix])-base
    y = ndimage.gaussian_filter1d(ndimage.median_filter(curve,3),1.)
    if abs(np.median(y[:5])) > .35 or min(y)<-.55:
        return
    # Vibrato recurs around a single center, typically at 4 to 8 Hz.
    peaks,_=find_peaks(y,distance=10,prominence=.20)
    if len(peaks)>=2:
        gaps=np.diff(peaks)
        if (allow_vibrato and np.ptp(y)<1.35 and abs(np.median(y))<.46
                and min(gaps)>=10 and max(gaps)<=30 and np.std(gaps)<5.):
            return {'technique':'vibrato'}
        return
    amplitude=round(np.percentile(y,95)*2)/2
    if not 1<=amplitude<=3 or max(y)>amplitude+.45:
        return
    # A bend has a smoothly traversed interval. A picked higher note or a
    # hammer typically crosses it within one analysis window.
    high = np.flatnonzero(y>=amplitude-.24)
    if len(high)<5:
        return
    top, drop = high[0],high[-1]
    start = np.flatnonzero(y[:top]<.21)
    if not len(start):
        return
    onset = start[-1]
    rise = y[onset:top+1]
    if (len(rise)<7 or np.max(np.diff(rise))>.39 or
            np.minimum(np.diff(rise),0).sum()<-.17 or
            np.ptp(db[onset:top+1])>9 or np.max(np.diff(db[onset:top+1]))>3):
        return
    if np.percentile(y[top:drop+1],10)<amplitude-.44:
        return
    # Do not misread a new pick attack at the higher pitch as a held bend.
    if np.max(treble[onset:top+1])-np.median(treble[onset:top+1])>14:
        return
    pos = lambda i: round(60*int(i)/(len(y)-1))
    first=max(1,min(59,pos(top)))
    points=[[0,0]]
    if 0<pos(onset)<first:
        points.append([pos(onset),0])
    points.append([first,amplitude])
    tail=np.median(y[-5:])
    if abs(tail)<.30:
        low=np.flatnonzero(y[drop:]<=.21)
        if not len(low) or low[0]<5 or np.max(abs(np.diff(y[drop:])))>.41:
            return
        end=pos(drop+low[0])
        if end<=first:
            return
        if first<pos(drop)<end:
            points.append([pos(drop),amplitude])
        if end<60:
            points.append([end,0])
        points.append([60,0])
    elif abs(tail-amplitude)<.29:
        points.append([60,amplitude])
    else:
        return
    return {'technique':'bend','bend':points}


def detect(notes, audio):
    """Recover clear fretted bends and vibrato on exposed lead passages.

    Only absorb notes on the original string when the intervening pitch
    trajectory is continuous. Leave ambiguous polyphony for review.
    """
    ordered=sorted(notes,key=lambda n:n['time'])
    removed=set()
    for i,n in enumerate(ordered):
        if (id(n) in removed or n.get('technique') or n.get('letRing') or
                n['fret']<=0 or n['midi']<50 or n['midi']>88):
            continue
        if i and ordered[i-1]['end']>n['time']+.03:
            continue
        group=[n]
        for b in ordered[i+1:i+5]:
            a=group[-1]
            if (b['string']!=n['string'] or abs(b['time']-a['end'])>.036
                    or b['tick']!=a['tick']+a['ticks'] or b.get('technique')
                    or b.get('letRing') or not 0<=b['midi']-n['midi']<=3
                    or b['end']-n['time']>2.5):
                break
            group.append(b)
        stop=min(n['time']+2.5,group[-1]['end'])
        if i+len(group)<len(ordered):
            stop=min(stop,ordered[i+len(group)]['time'])
        if stop-n['time']<.30:
            continue
        times=np.arange(n['time']+.016,stop-.014,.008)
        path=contour(audio,times,lo=n['midi']-1.5,hi=n['midi']+4)
        for count in range(len(group),0,-1):
            end=group[count-1]['end']
            if end>stop+.03 or end-n['time']<.30:
                continue
            shape=_shape(path[times < end-.012],n['midi'],count==1)
            if not shape:
                continue
            if count>1:
                heights=[v for _,v in shape['bend']]
                if (abs(group[count-1]['midi']-n['midi']-heights[-1])>.6
                        or any(b['midi']>n['midi']+max(heights)+.55 for b in group[:count])):
                    continue
            n.update(shape)
            n['ticks']=group[count-1]['tick']+group[count-1]['ticks']-n['tick']
            n['end']=end
            removed.update(id(b) for b in group[1:count])
            break
    if removed:
        notes[:]=[n for n in notes if id(n) not in removed]
