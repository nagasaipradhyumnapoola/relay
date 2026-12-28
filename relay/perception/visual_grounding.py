"""Fast, local-only grounding of explicitly described simple visual targets.

This is deliberately a *precision* route, not a general vision model. A unique
color/shape component can avoid VLM inference; ambiguity falls through to AI
or user confirmation. Coordinates are normalized and still pass the desktop
agent's existing foreground, pixel revalidation and safety checks.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

# Hue in PIL's 0..255 HSV range. Saturation/value gates remove gray chrome.
_HUES = {
    "red": ((0, 12), (244,255)), "orange": ((13, 28),),
    "yellow": ((29, 45),), "green": ((46, 112),),
    "teal": ((113, 139),), "cyan": ((130, 151),),
    "blue": ((152, 190),), "purple": ((191, 218),),
    "pink": ((219, 243),),
}
_WORDS = "|".join(_HUES)
_SHAPES = r"circle|square|rectangle"
_TARGET = re.compile(
    rf"^(?:please\s+)?(?:visually\s+)?(?:click|tap|select)\s+(?:on\s+)?(?:the\s+)?"
    rf"({_WORDS})\s+({_SHAPES})(?:\s+(?:icon|shape|button))?"
    r"(?:\s+(?:on|in)\s+(?:the\s+)?(?:current\s+)?(?:screen|canvas|window|image))?"
    rf"(?:,?\s+not\s+(?:the\s+)?(?:{_WORDS})\s+(?:{_SHAPES}))?"
    r"[.!]?(?:\s+do not leave this window[.!]?)?$",
    re.I,
)


@dataclass(frozen=True)
class Target:
    color: str
    shape: str

    @property
    def label(self):
        return f"{self.color} {self.shape}"


def direct_target(goal: str) -> Target | None:
    """A single explicit click, never an extracted phrase from a complex goal."""
    m = _TARGET.fullmatch(goal.strip())
    return Target(m[1].lower(),m[2].lower()) if m else None


def _components(mask):
    """8-connected horizontal runs. Work proportional to foreground runs,
    avoiding Python flood fills of every pixel and optional CV dependencies."""
    import numpy as np
    height, width=mask.shape
    parents=[]; stats=[]; prev=[]
    def root(i):
        while parents[i]!=i:
            parents[i]=parents[parents[i]]
            i=parents[i]
        return i
    def union(a,b):
        a,b=root(a),root(b)
        if a!=b:
            # Stable deterministic representative.
            if a>b: a,b=b,a
            parents[b]=a
    for y in range(height):
        edges=np.flatnonzero(np.diff(np.pad(mask[y],(1,1),constant_values=False).astype(np.int8)))
        row=[]; j=0
        for left,right in zip(edges[::2],edges[1::2]):
            left,right=int(left),int(right) # right is exclusive
            i=len(parents); parents.append(i); stats.append((left,y,right,y+1,right-left))
            row.append((left,right,i))
            while j<len(prev) and prev[j][1]<left: j+=1
            k=j
            while k<len(prev) and prev[k][0]<=right:
                union(i,prev[k][2]); k+=1
            # Refuse unusually noisy masks instead of spending seconds in Python.
            if len(parents)>24000: return []
        prev=row
    groups={}
    for i,(l,t,r,b,n) in enumerate(stats):
        k=root(i)
        if k not in groups: groups[k]=[l,t,r,b,n]
        else:
            a=groups[k]
            a[:]=[min(l,a[0]),min(t,a[1]),max(r,a[2]),max(b,a[3]),n+a[4]]
    return groups.values()


def locate(frame, target: Target, *, detailed=False):
    """Return one high-confidence component center, or abstain. Never guess."""
    try:
        import numpy as np
        from PIL import Image
        im=frame.image.convert("HSV")
        im.thumbnail((768, 600), Image.Resampling.NEAREST)
        hsv=np.asarray(im)
        h,s,v=hsv[:,:,0],hsv[:,:,1],hsv[:,:,2]
        color=np.zeros(h.shape,dtype=bool)
        for lo,hi in _HUES[target.color]:
            color|=(h>=lo)&(h<=hi)
        mask=color&(s>=90)&(v>=65)
        height,width=mask.shape
        matches=[]
        for l,t,r,b,area in _components(mask):
            w,ht=r-l,b-t
            if min(w,ht)<16 or area<220 or area>width*height*.22 or l<=2 or t<=2 or r>=width-2 or b>=height-2:
                continue
            aspect=w/ht
            fill=area/(w*ht)
            cx,cy=(l+r-1)//2,(t+b-1)//2
            if not mask[cy,cx]:
                continue
            if target.shape=="circle":
                # Solid round region; corners must be background, avoiding
                # rectangular controls and connected irregular color blobs.
                corners=(mask[t,l],mask[t,r-1],mask[b-1,l],mask[b-1,r-1])
                ok=.82<=aspect<=1.22 and .70<=fill<=.86 and not any(corners)
            elif target.shape=="square":
                ok=.88<=aspect<=1.14 and fill>=.91
            else:
                ok=fill>=.91 and (aspect>=1.28 or aspect<=.78)
            if ok:
                x,y=round(1000*cx/max(1,width-1)),round(1000*cy/max(1,height-1))
                if frame.point(x,y): matches.append((x,y))
        if len(matches)==1:
            x,y=matches[0]
            result={"action":"visual_click","x":x,"y":y,"label":target.label}
            return (result,"unique") if detailed else result
        if len(matches)>1 and detailed:
            return None,"ambiguous"
    except (ImportError, ValueError, KeyError, AttributeError):
        pass
    return (None,"unresolved") if detailed else None
