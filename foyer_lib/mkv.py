"""Just enough Matroska to fetch a stretch of a film without reading the rest: the header, once, and the index (Cues),
once; then, for a stretch, the clusters that hold it, in one ranged read.

A Matroska file is a tree of EBML elements: an ID, a size, then the content. The Segment holds a SeekHead (where the
other top-level elements are), Info (the timestamp scale), Tracks (the codecs), Cues (for each keyframe, its time and
the byte position of its cluster) and the clusters themselves. Fed the bytes before the first cluster, with the
Segment's size made unknown, and then any run of whole clusters, ffmpeg reads it as a short film that starts at the
first cluster's time. Only reading: nothing is written anywhere."""

IDS = {"EBML": 0x1A45DFA3, "Segment": 0x18538067, "SeekHead": 0x114D9B74, "Seek": 0x4DBB, "SeekID": 0x53AB,
       "SeekPosition": 0x53AC, "Info": 0x1549A966, "TimecodeScale": 0x2AD7B1, "Cues": 0x1C53BB6B, "CuePoint": 0xBB,
       "CueTime": 0xB3, "CueTrackPositions": 0xB7, "CueClusterPosition": 0xF1, "Cluster": 0x1F43B675}
HEAD_MAX = 32 << 20                 # look this far for the first cluster (fonts attached to a film can come first)


class NotIndexed(ValueError):
    """Not a Matroska file, or one without Cues: it can only be read straight through."""


def vint(b, i, keep_marker):
    """(value, length, all ones) of the variable-length integer at b[i]: an element ID keeps its marker bit, a size doesn't."""
    if i >= len(b):
        raise IndexError(i)
    first, n, mask = b[i], 1, 0x80
    while n <= 8 and not first & mask:
        n, mask = n + 1, mask >> 1
    if n > 8:
        raise NotIndexed("not EBML")
    if i + n > len(b):
        raise IndexError(i)
    v = first if keep_marker else first & (mask - 1)
    for k in range(1, n):
        v = (v << 8) | b[i + k]
    return v, n, (not keep_marker) and v == (1 << (7 * n)) - 1


def header(b, i):
    """(element id, size or None when unknown, length of the id and size)."""
    eid, n1, _ = vint(b, i, True)
    size, n2, unknown = vint(b, i + n1, False)
    return eid, (None if unknown else size), n1 + n2


def children(b, start, end):
    """(id, where it starts, where its content starts, where it ends) for each element in b[start:end]."""
    i = start
    while i < end:
        eid, size, h = header(b, i)
        stop = i + h + size if size is not None else end
        yield eid, i, i + h, stop
        if size is None:
            return
        i = stop


def uint(b, s, e):
    v = 0
    for x in b[s:e]:
        v = (v << 8) | x
    return v


class Index:
    """A film's header and its clusters' times and places. `read(start, end)` gives the bytes start..end-1."""

    def __init__(self, read, size):
        self.read, self.size = read, size
        b = read(0, min(size, 1 << 20))
        eid, esize, h = header(b, 0)
        if eid != IDS["EBML"] or esize is None:
            raise NotIndexed("not a Matroska file")
        seg_at = h + esize
        eid, _, sh = header(b, seg_at)
        if eid != IDS["Segment"]:
            raise NotIndexed("no Segment")
        self.data = seg_at + sh                     # positions in the SeekHead and the Cues count from here
        scale, cues_at, first = 1_000_000, None, None
        while first is None:
            try:
                for eid, s, cs, e in children(b, self.data, len(b)):
                    if eid == IDS["Cluster"]:
                        first = s
                        break
                    if e > len(b):
                        raise IndexError(e)
                    if eid == IDS["SeekHead"]:
                        for sid, _, ss, se in children(b, cs, e):
                            if sid == IDS["Seek"]:
                                got = {k: uint(b, ks, ke) for k, _, ks, ke in children(b, ss, se)}
                                if got.get(IDS["SeekID"]) == IDS["Cues"]:
                                    cues_at = got.get(IDS["SeekPosition"])
                    elif eid == IDS["Info"]:
                        for k, _, ks, ke in children(b, cs, e):
                            if k == IDS["TimecodeScale"]:
                                scale = uint(b, ks, ke)
                else:
                    raise IndexError(len(b))
            except IndexError:                      # the header runs past what was read: read more
                if len(b) >= min(size, HEAD_MAX):
                    raise NotIndexed("no cluster near the start") from None
                b = read(0, min(size, len(b) * 4))
        if cues_at is None:
            raise NotIndexed("no Cues")
        size_len = sh - 4                           # the Segment's size, made unknown (all ones), so ffmpeg reads on
        head = bytearray(b[:first])
        head[seg_at + 4:seg_at + sh] = bytes([(0x100 >> size_len) | ((1 << (8 - size_len)) - 1)] + [0xFF] * (size_len - 1))
        self.head = bytes(head)
        at = self.data + cues_at
        cb = read(at, min(size, at + 16))
        eid, csize, ch = header(cb, 0)
        if eid != IDS["Cues"] or csize is None:
            raise NotIndexed("the SeekHead's Cues aren't there")
        cb = read(at, min(size, at + ch + csize))
        points = []
        for eid, _, ps, pe in children(cb, ch, len(cb)):
            if eid != IDS["CuePoint"]:
                continue
            t = pos = None
            for k, _, ks, ke in children(cb, ps, pe):
                if k == IDS["CueTime"]:
                    t = uint(cb, ks, ke)
                elif k == IDS["CueTrackPositions"]:
                    for k2, _, s2, e2 in children(cb, ks, ke):
                        if k2 == IDS["CueClusterPosition"]:
                            pos = uint(cb, s2, e2)
            if t is not None and pos is not None:
                points.append((t * scale / 1e9, pos))
        points.sort()
        self.cues = []
        for t, p in points:
            if not self.cues or p > self.cues[-1][1]:
                self.cues.append((t, p))
        if len(self.cues) < 2:
            raise NotIndexed("too few Cues")
        self.times = [c[0] for c in self.cues]

    def span(self, start, length):
        """(first byte, end byte, time of the first cluster) of the clusters holding start..start+length seconds, or None
        past the last cluster that can be bounded."""
        import bisect
        i = max(0, bisect.bisect_right(self.times, start) - 1)
        j = bisect.bisect_left(self.times, start + length)
        if j >= len(self.cues):
            return None
        if j <= i:
            j = i + 1
        return self.data + self.cues[i][1], self.data + self.cues[j][1], self.cues[i][0]
