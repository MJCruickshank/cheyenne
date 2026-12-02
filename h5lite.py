"""
CHEYENNE - a small read-only HDF5 reader in pure Python (standard library only).

It reads just enough of the format to pull a window out of a large chunked dataset over HTTP
range requests, without downloading the file: superblocks 0-3, object headers 1-2, old-style
(symbol table) and new-style (compact and dense) groups, simple attributes, contiguous and
chunked layouts (B-tree v1, single chunk, implicit and fixed-array indexes), and the deflate,
shuffle and Fletcher-32 filters. Numeric and compound datatypes are returned as raw bytes with
a description, for the caller to decode.

    f = H5(read)              # read(offset, length) -> bytes
    ds = f.get('/science/LSAR/GSLC/grids/frequencyA/HH')
    raw = ds.read_window(r0, r1, c0, c1)

Unsupported features raise H5Error with a description.
"""

import struct
import zlib

UNDEF = 0xFFFFFFFFFFFFFFFF


class H5Error(Exception):
    pass


class _Buf:
    """Sequential little-endian reader over a bytes object."""

    def __init__(self, data, pos=0):
        self.d, self.p = data, pos

    def u(self, n):
        v = int.from_bytes(self.d[self.p:self.p + n], "little")
        self.p += n
        return v

    def raw(self, n):
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def skip(self, n):
        self.p += n

    def align(self, base, n=8):
        self.p = base + ((self.p - base + n - 1) // n) * n


class Datatype:
    def __init__(self, cls, size, order="<", signed=False, members=None, desc=""):
        self.cls, self.size, self.order, self.signed, self.members, self.desc = cls, size, order, signed, members, desc

    def describe(self):
        if self.cls == 1:
            return {"kind": "float", "size": self.size, "order": self.order}
        if self.cls == 0:
            return {"kind": "int", "size": self.size, "signed": self.signed, "order": self.order}
        if self.cls == 6:
            return {"kind": "compound", "size": self.size, "members": [{"name": n, "offset": o, **t.describe()} for n, o, t in self.members]}
        return {"kind": "class%d" % self.cls, "size": self.size}


def parse_datatype(b):
    """Datatype message at the reader's position. Returns Datatype; leaves the reader after it."""
    cv = b.u(1)
    cls, ver = cv & 0x0F, cv >> 4
    bits = b.u(3)
    size = b.u(4)
    if cls == 0:                                    # fixed-point
        b.skip(4)
        return Datatype(0, size, ">" if bits & 1 else "<", bool(bits & 8))
    if cls == 1:                                    # floating point
        b.skip(12)
        return Datatype(1, size, ">" if bits & 1 else "<")
    if cls == 6:                                    # compound
        n = bits & 0xFFFF
        members = []
        for _ in range(n):
            nstart = b.p
            end = b.d.index(b"\0", b.p)
            name = b.d[b.p:end].decode("utf-8", "replace")
            b.p = end + 1
            if ver < 3:
                b.align(nstart, 8)
            if ver == 1:
                off = b.u(4)
                b.skip(1 + 3 + 4 + 4 + 16)              # dimensionality, reserved, permutation, reserved, dims
            elif ver == 2:
                off = b.u(4)
            else:
                width = 1 if size < 256 else 2 if size < 65536 else 3 if size < 16777216 else 4
                off = b.u(width)
            members.append((name, off, parse_datatype(b)))
        return Datatype(6, size, members=members)
    if cls == 3:                                    # string
        return Datatype(3, size)
    if cls in (4, 5):                               # bitfield, opaque
        if cls == 5:
            tag_len = bits & 0xFF
            b.skip(tag_len)
        else:
            b.skip(4)
        return Datatype(cls, size)
    if cls == 8:                                    # enumeration: base type, then names and values
        base = parse_datatype(b)
        n = bits & 0xFFFF
        for _ in range(n):
            nstart = b.p
            end = b.d.index(b"\0", b.p)
            b.p = end + 1
            if ver < 3:
                b.align(nstart, 8)
        b.skip(n * base.size)
        return Datatype(8, size, base.order, base.signed, desc="enum")
    if cls == 9:                                    # variable length: skip the base type
        parse_datatype(b)
        return Datatype(9, size)
    raise H5Error("unsupported datatype class %d" % cls)


class Dataset:
    def __init__(self, f, name, shape, dtype, layout, filters, attrs):
        self.f, self.name, self.shape, self.dtype, self.layout, self.filters, self.attrs = f, name, shape, dtype, layout, filters, attrs
        self._chunk_index = None

    @property
    def chunks(self):
        return self.layout.get("chunk")

    def read_all(self):
        if not self.shape:
            return self.read_window()
        return self.read_window(*sum(([0, n] for n in self.shape), []))

    def read_window(self, *bounds):
        """Raw bytes of the hyperslab [r0:r1, c0:c1, ...] (one pair of bounds per dimension), C order."""
        rank = len(self.shape)
        if rank == 0:
            lo, hi = [], []
        else:
            if len(bounds) != 2 * rank:
                raise H5Error("need %d bounds for %s" % (2 * rank, self.name))
            lo, hi = list(bounds[0::2]), list(bounds[1::2])
            for d in range(rank):
                if not 0 <= lo[d] < hi[d] <= self.shape[d]:
                    raise H5Error("window %s out of range %s" % ((lo, hi), self.shape))
        es = self.dtype.size
        kind = self.layout["class"]
        out_shape = [h - l for l, h in zip(lo, hi)]
        out = bytearray(es * _prod(out_shape))
        if kind == "compact":
            self._copy_from(self.layout["data"], self.shape, [0] * rank, lo, hi, out, out_shape)
        elif kind == "contiguous":
            if self.layout["address"] == UNDEF:
                return bytes(out)                       # never written: fill value (zeros)
            if rank == 0:
                return self.f.read(self.layout["address"], es)
            # read row runs along the last dimension
            strides = _strides(self.shape)
            for idx in _iter_index(lo[:-1], hi[:-1]):
                start = sum(i * s for i, s in zip(idx + [lo[-1]], strides))
                data = self.f.read(self.layout["address"] + start * es, out_shape[-1] * es)
                pos = sum((i - l) * s for i, l, s in zip(idx, lo[:-1], _strides(out_shape)[:-1]))
                out[pos * es:(pos + out_shape[-1]) * es] = data
        elif kind == "chunked":
            ch = self.layout["chunk"]
            index = self.chunk_index()
            lo_c = [l // c for l, c in zip(lo, ch)]
            hi_c = [(h - 1) // c for h, c in zip(hi, ch)]
            wanted = [ci for ci in _iter_index(lo_c, [h + 1 for h in hi_c])]
            entries = [(ci, index.get(tuple(ci))) for ci in wanted]
            fetched = self.f.read_many([(e[0], e[1]) for _, e in entries if e])
            got = {}
            for (ci, e) in entries:
                if e:
                    got[tuple(ci)] = fetched[(e[0], e[1])]
            for ci in wanted:
                key = tuple(ci)
                origin = [c * s for c, s in zip(ci, ch)]
                if key not in got:
                    continue                            # unwritten chunk: fill value (zeros)
                raw = got[key]
                mask = index[key][2]
                data = self._unfilter(raw, mask)
                need = es * _prod(ch)
                if len(data) < need:
                    raise H5Error("chunk %s decoded to %d bytes, expected %d" % (key, len(data), need))
                self._copy_from(data, ch, origin, lo, hi, out, out_shape)
        else:
            raise H5Error("unsupported layout %s" % kind)
        return bytes(out)

    def _copy_from(self, data, block_shape, origin, lo, hi, out, out_shape):
        """Copy the part of a block (shape block_shape at origin) inside [lo, hi) into out."""
        es = self.dtype.size
        rank = len(block_shape)
        if rank == 0:
            out[:es] = data[:es]
            return
        a = [max(l, o) for l, o in zip(lo, origin)]
        b = [min(h, o + s) for h, o, s in zip(hi, origin, block_shape)]
        if any(x >= y for x, y in zip(a, b)):
            return
        bs, os_ = _strides(block_shape), _strides(out_shape)
        run = (b[-1] - a[-1]) * es
        for idx in _iter_index(a[:-1], b[:-1]):
            src = (sum((i - o) * s for i, o, s in zip(idx, origin[:-1], bs[:-1])) + (a[-1] - origin[-1])) * es
            dst = (sum((i - l) * s for i, l, s in zip(idx, lo[:-1], os_[:-1])) + (a[-1] - lo[-1])) * es
            out[dst:dst + run] = data[src:src + run]

    def _unfilter(self, raw, mask):
        data = raw
        for i, (fid, cvals) in reversed(list(enumerate(self.filters))):
            if mask & (1 << i):
                continue                                # filter skipped for this chunk
            if fid == 1:
                data = zlib.decompress(data)
            elif fid == 2:
                data = _unshuffle(data, cvals[0] if cvals else self.dtype.size)
            elif fid == 3:
                data = data[:-4]                        # Fletcher-32 checksum, not verified
            else:
                raise H5Error("unsupported filter %d on %s" % (fid, self.name))
        return data

    def chunk_index(self):
        if self._chunk_index is None:
            self._chunk_index = self.f._chunk_index(self)
        return self._chunk_index


class H5:
    def __init__(self, read, read_many=None):
        """read(offset, length) -> bytes. read_many(list of (offset, length)) -> {key: bytes} (optional, for parallel fetches)."""
        self._read = read
        self._read_many = read_many
        self._superblock()

    # ------------------------------------------------------------------ io

    def read(self, off, n):
        data = self._read(self.base + off, n)
        if len(data) < n:
            raise H5Error("short read at %d (%d of %d bytes)" % (off, len(data), n))
        return data

    def read_many(self, spans):
        spans = list(dict.fromkeys(spans))
        if self._read_many:
            got = self._read_many([(self.base + o, n) for o, n in spans])
            return {(o, n): got[(self.base + o, n)] for o, n in spans}
        return {(o, n): self.read(o, n) for o, n in spans}

    def addr(self, b):
        return b.u(self.so)

    def length(self, b):
        return b.u(self.sl)

    # ------------------------------------------------------------------ superblock

    def _superblock(self):
        self.base = 0
        for at in (0, 512, 1024, 2048, 4096, 8192, 16384):
            head = self._read(at, 9)
            if head[:8] == b"\x89HDF\r\n\x1a\n":
                break
        else:
            raise H5Error("not an HDF5 file")
        d = self._read(at, 256)
        ver = d[8]
        b = _Buf(d, 9)
        if ver in (0, 1):
            b.skip(1 + 1 + 1)                           # free-space, root group, reserved
            b.skip(1)                                   # shared header version
            self.so, self.sl = b.u(1), b.u(1)
            b.skip(1)
            b.skip(2 + 2)                               # group leaf K, internal K
            b.skip(4)                                   # flags
            if ver == 1:
                b.skip(2 + 2)
            base = self.addr(b)
            b.skip(self.so * 3)                         # free space, EOF, driver
            b.skip(self.so)                             # root entry: link name offset
            self.root = self.addr(b)
            cache = b.u(4)
            b.skip(4)
            self.root_scratch = (self.addr(b), self.addr(b)) if cache == 1 else None
        elif ver in (2, 3):
            self.so, self.sl = d[9], d[10]
            b = _Buf(d, 12)
            base = self.addr(b)
            b.skip(self.so * 2)                         # superblock extension, EOF
            self.root = self.addr(b)
            self.root_scratch = None
        else:
            raise H5Error("unsupported superblock version %d" % ver)
        self.base = at if base == 0 else base

    # ------------------------------------------------------------------ object headers

    def _messages(self, addr):
        """All messages of an object header: list of (type, bytes)."""
        out = []
        first = self.read(addr, 16)
        if first[:4] == b"OHDR":
            d = self.read(addr, 4096)
            b = _Buf(d, 4)
            b.u(1)
            flags = b.u(1)
            if flags & 0x20:
                b.skip(16)
            if flags & 0x10:
                b.skip(4)
            size = b.u(1 << (flags & 3))
            if b.p + size + 4 > len(d):
                d = self.read(addr, b.p + size + 4)
            blocks = [(d, b.p, b.p + size)]
            creation = bool(flags & 0x04)
            while blocks:
                data, p, end = blocks.pop(0)
                b = _Buf(data, p)
                while b.p + 4 <= end:
                    mtype, msize = b.u(1), b.u(2)
                    b.u(1)                      # message flags: not needed
                    if creation:
                        b.skip(2)
                    body = b.raw(msize)
                    if mtype == 0x10:
                        cb = _Buf(body)
                        caddr, clen = self.addr(cb), self.length(cb)
                        cd = self.read(caddr, clen)
                        if cd[:4] != b"OCHK":
                            raise H5Error("bad continuation block")
                        blocks.append((cd, 4, clen - 4))
                    elif mtype != 0:
                        out.append((mtype, body))
        else:
            if first[0] != 1:
                raise H5Error("unsupported object header version %d at %d" % (first[0], addr))
            nmsg = int.from_bytes(first[2:4], "little")
            size = int.from_bytes(first[8:12], "little")
            blocks = [(addr + 16, size)]
            seen = 0
            while blocks and seen < nmsg:
                baddr, blen = blocks.pop(0)
                data = self.read(baddr, blen)
                b = _Buf(data)
                while b.p + 8 <= blen and seen < nmsg:
                    mtype, msize = b.u(2), b.u(2)
                    b.skip(4)
                    body = b.raw(msize)
                    seen += 1
                    if mtype == 0x10:
                        cb = _Buf(body)
                        blocks.append((self.addr(cb), self.length(cb)))
                    elif mtype != 0:
                        out.append((mtype, body))
        return out

    # ------------------------------------------------------------------ groups

    def _links(self, addr, scratch=None):
        """name -> object header address for the members of the group at addr."""
        links = {}
        msgs = self._messages(addr)
        for t, body in msgs:
            if t == 0x11:                               # symbol table (old-style group)
                b = _Buf(body)
                links.update(self._symbol_table(self.addr(b), self.addr(b)))
            elif t == 0x06:                             # link (compact new-style group)
                name, target = self._link_message(body)
                if target is not None:
                    links[name] = target
            elif t == 0x02:                             # link info (dense new-style group)
                b = _Buf(body)
                b.u(1)
                flags = b.u(1)
                if flags & 1:
                    b.skip(8)
                heap, name_index = self.addr(b), self.addr(b)
                if heap != UNDEF and name_index != UNDEF:
                    fh = _FractalHeap(self, heap)
                    for rec in _btree2_records(self, name_index):
                        hid = rec[4:]                       # 4-byte name hash, then the heap ID
                        name, target = self._link_message(fh.get(hid))
                        if target is not None:
                            links[name] = target
        if not links and scratch:
            links.update(self._symbol_table(*scratch))
        return links

    def _link_message(self, body):
        b = _Buf(body)
        b.u(1)
        flags = b.u(1)
        ltype = b.u(1) if flags & 0x08 else 0
        if flags & 0x04:
            b.skip(8)
        if flags & 0x10:
            b.skip(1)
        nlen = b.u(1 << (flags & 3))
        name = b.raw(nlen).decode("utf-8", "replace")
        if ltype == 0:
            return name, self.addr(b)
        return name, None                               # soft or external link: not followed

    def _symbol_table(self, btree, heap):
        hd = self.read(heap, 32 + 2 * self.sl + self.so)
        if hd[:4] != b"HEAP":
            raise H5Error("bad local heap")
        hb = _Buf(hd, 8)
        seg_size = self.length(hb)
        self.length(hb)
        seg_addr = self.addr(hb)
        names = self.read(seg_addr, seg_size)
        links = {}
        for node in self._btree1_leaves(btree):
            sd = self.read(node, 8 + 1000 * (2 * self.so + 24))
            if sd[:4] != b"SNOD":
                raise H5Error("bad symbol node")
            n = int.from_bytes(sd[6:8], "little")
            b = _Buf(sd, 8)
            for _ in range(n):
                name_off, obj = self.addr(b), self.addr(b)
                b.skip(4 + 4 + 16)
                end = names.index(b"\0", name_off)
                links[names[name_off:end].decode("utf-8", "replace")] = obj
        return links

    def _btree1_leaves(self, addr):
        """Child addresses at level 0 of a group (type 0) v1 B-tree."""
        out = []
        d = self.read(addr, 24 + 2 * self.so)
        if d[:4] != b"TREE":
            raise H5Error("bad B-tree node")
        level, used = d[5], int.from_bytes(d[6:8], "little")
        size = 8 + 2 * self.so + used * (self.sl + self.so) + self.sl
        d = self.read(addr, size)
        b = _Buf(d, 8 + 2 * self.so)
        for _ in range(used):
            b.skip(self.sl)
            child = self.addr(b)
            if level == 0:
                out.append(child)
            else:
                out.extend(self._btree1_leaves(child))
        return out

    # ------------------------------------------------------------------ objects

    def get(self, path):
        """The Dataset (or group addresses dict) at an absolute path."""
        addr, scratch = self.root, self.root_scratch
        parts = [p for p in path.split("/") if p]
        for i, p in enumerate(parts):
            links = self._links(addr, scratch)
            if p not in links:
                raise KeyError("%s not found (have: %s)" % ("/" + "/".join(parts[:i + 1]), ", ".join(sorted(links)[:30])))
            addr, scratch = links[p], None
        return self.object(addr, "/" + "/".join(parts))

    def object(self, addr, name="?"):
        msgs = self._messages(addr)
        types = {t for t, _ in msgs}
        if 0x08 not in types:
            return Group(self, addr, name)
        shape, dtype, layout, filters, attrs = [], None, None, [], {}
        for t, body in msgs:
            if t == 0x01:
                shape = self._dataspace(body)
            elif t == 0x03:
                dtype = parse_datatype(_Buf(body))
            elif t == 0x08:
                layout = self._layout(body, len(shape))
            elif t == 0x0B:
                filters = self._filters(body)
        for t, body in msgs:
            if t == 0x0C:
                try:
                    k, v = self._attribute(body)
                    attrs[k] = v
                except (H5Error, ValueError, IndexError):
                    pass
        return Dataset(self, name, shape, dtype, layout, filters, attrs)

    def _dataspace(self, body):
        b = _Buf(body)
        ver, rank = b.u(1), b.u(1)
        b.u(1)                                  # flags: not needed
        if ver == 1:
            b.skip(5)
        else:
            b.skip(1)
        return [self.length(b) for _ in range(rank)]

    def _layout(self, body, rank):
        b = _Buf(body)
        ver = b.u(1)
        if ver < 3:
            raise H5Error("unsupported layout message version %d" % ver)
        cls = b.u(1)
        if cls == 0:
            n = b.u(2)
            return {"class": "compact", "data": b.raw(n)}
        if cls == 1:
            return {"class": "contiguous", "address": self.addr(b), "size": self.length(b)}
        if cls != 2:
            raise H5Error("unsupported layout class %d" % cls)
        if ver == 3:
            dims = b.u(1)
            addr = self.addr(b)
            chunk = [b.u(4) for _ in range(dims)]
            return {"class": "chunked", "index": "btree1", "address": addr, "chunk": chunk[:-1], "elem": chunk[-1]}
        flags = b.u(1)
        dims = b.u(1)
        enc = b.u(1)
        chunk = [b.u(enc) for _ in range(dims)]
        itype = b.u(1)
        info = {"class": "chunked", "chunk": chunk[:-1], "elem": chunk[-1], "flags": flags}
        if itype == 1:
            info["index"] = "single"
            if flags & 2:
                info["filtered_size"], info["filter_mask"] = self.length(b), b.u(4)
        elif itype == 2:
            info["index"] = "implicit"
        elif itype == 3:
            info["index"] = "fixed"
            info["page_bits"] = b.u(1)
        elif itype == 4:
            info["index"] = "extensible"
            b.skip(5)
        elif itype == 5:
            info["index"] = "btree2"
            b.skip(6)
        else:
            raise H5Error("unknown chunk index type %d" % itype)
        info["address"] = self.addr(b)
        return info

    def _filters(self, body):
        b = _Buf(body)
        ver, n = b.u(1), b.u(1)
        out = []
        if ver == 1:
            b.skip(6)
        for _ in range(n):
            fid = b.u(2)
            nlen = b.u(2) if (ver == 1 or fid >= 256) else 0
            b.u(2)
            nval = b.u(2)
            if nlen:
                start = b.p
                b.skip(nlen)
                if ver == 1:
                    b.align(start, 8)
            vals = [b.u(4) for _ in range(nval)]
            if ver == 1 and nval % 2:
                b.skip(4)
            out.append((fid, vals))
        return out

    def _attribute(self, body):
        b = _Buf(body)
        ver = b.u(1)
        b.u(1)
        nsize, tsize, ssize = b.u(2), b.u(2), b.u(2)
        if ver == 3:
            b.skip(1)
        start = b.p
        name = b.raw(nsize).rstrip(b"\0").decode("utf-8", "replace")
        if ver == 1:
            b.p = start + ((nsize + 7) // 8) * 8
        tstart = b.p
        dtype = parse_datatype(_Buf(b.d, b.p))
        b.p = tstart + (((tsize + 7) // 8) * 8 if ver == 1 else tsize)
        shape = self._dataspace(b.d[b.p:b.p + ssize])
        b.p += ((ssize + 7) // 8) * 8 if ver == 1 else ssize
        n = _prod(shape) if shape else 1
        data = b.raw(dtype.size * n)
        return name, _decode_simple(dtype, data, n)

    # ------------------------------------------------------------------ chunk indexes

    def _chunk_index(self, ds):
        """{chunk grid index tuple: (address, stored size, filter mask)}"""
        lay = ds.layout
        ch, shape = lay["chunk"], ds.shape
        grid = [(s + c - 1) // c for s, c in zip(shape, ch)]
        raw_size = ds.dtype.size * _prod(ch)
        kind = lay["index"]
        out = {}
        if lay["address"] == UNDEF:
            return out
        if kind == "btree1":
            self._btree1_chunks(lay["address"], len(ch), ch, out)
        elif kind == "single":
            size = lay.get("filtered_size", raw_size)
            out[tuple([0] * len(ch))] = (lay["address"], size, lay.get("filter_mask", 0))
        elif kind == "implicit":
            for i, ci in enumerate(_iter_index([0] * len(grid), grid)):
                out[tuple(ci)] = (lay["address"] + i * raw_size, raw_size, 0)
        elif kind == "fixed":
            self._fixed_array(lay, grid, raw_size, bool(ds.filters), out)
        else:
            raise H5Error("unsupported chunk index '%s' for %s" % (kind, ds.name))
        return out

    def _btree1_chunks(self, addr, rank, ch, out):
        d = self.read(addr, 8 + 2 * self.so)
        if d[:4] != b"TREE" or d[4] != 1:
            raise H5Error("bad chunk B-tree node")
        level, used = d[5], int.from_bytes(d[6:8], "little")
        key = 8 + 8 * (rank + 1)
        d = self.read(addr, 8 + 2 * self.so + used * (key + self.so) + key)
        b = _Buf(d, 8 + 2 * self.so)
        for _ in range(used):
            size, mask = b.u(4), b.u(4)
            offs = [b.u(8) for _ in range(rank + 1)]
            child = self.addr(b)
            if level == 0:
                out[tuple(o // c for o, c in zip(offs[:-1], ch))] = (child, size, mask)
            else:
                self._btree1_chunks(child, rank, ch, out)

    def _fixed_array(self, lay, grid, raw_size, filtered, out):
        hd = self.read(lay["address"], 12 + self.sl + self.so + 4)
        if hd[:4] != b"FAHD":
            raise H5Error("bad fixed array header")
        b = _Buf(hd, 5)
        client, esize, page_bits = b.u(1), b.u(1), b.u(1)
        n = self.length(b)
        dblock = self.addr(b)
        if dblock == UNDEF:
            return
        prefix = 4 + 1 + 1 + self.so
        page = 1 << page_bits
        paged = n > page
        if paged:
            npages = (n + page - 1) // page
            prefix += (npages + 7) // 8 + 4         # page-init bitmap, checksum
            total = prefix + n * esize + npages * 4
        else:
            total = prefix + n * esize + 4
        d = self.read(dblock, total)
        if d[:4] != b"FADB":
            raise H5Error("bad fixed array data block")
        coords = list(_iter_index([0] * len(grid), grid))
        p = prefix
        for i in range(min(n, len(coords))):
            if paged and i and i % page == 0:
                p += 4                                  # checksum ending the previous page
            b = _Buf(d, p)
            a = self.addr(b)
            if client == 1:
                size = b.u(esize - self.so - 4)
                mask = b.u(4)
            else:
                size, mask = raw_size, 0
            p += esize
            if a != UNDEF:
                out[tuple(coords[i])] = (a, size, mask)

    # ------------------------------------------------------------------ walking

    def walk(self, max_items=4000):
        """Every object below the root: list of (path, 'group' | dataset description)."""
        out = []
        stack = [("", self.root, self.root_scratch)]
        seen = set()
        while stack and len(out) < max_items:
            path, addr, scratch = stack.pop()
            if addr in seen:
                continue
            seen.add(addr)
            for name, child in sorted(self._links(addr, scratch).items(), reverse=True):
                p = path + "/" + name
                obj = self.object(child, p)
                if isinstance(obj, Group):
                    out.append((p, "group"))
                    stack.append((p, child, None))
                else:
                    out.append((p, {"shape": obj.shape, "dtype": obj.dtype.describe() if obj.dtype else None,
                                    "chunks": obj.chunks, "filters": [f for f, _ in obj.filters]}))
        return out


class Group:
    def __init__(self, f, addr, name):
        self.f, self.addr, self.name = f, addr, name

    def keys(self):
        return sorted(self.f._links(self.addr))


# ---------------------------------------------------------------------- fractal heap and v2 B-tree


class _FractalHeap:
    def __init__(self, f, addr):
        self.f = f
        d = f.read(addr, 200)
        if d[:4] != b"FRHP":
            raise H5Error("bad fractal heap")
        b = _Buf(d, 5)
        self.id_len, filt_len = b.u(2), b.u(2)
        self.flags = b.u(1)
        self.max_obj = b.u(4)
        f.length(b)                                     # next huge object ID
        f.addr(b)                                       # huge object B-tree
        f.length(b); f.addr(b)                          # free space, free-space manager
        f.length(b); f.length(b); f.length(b)           # managed space, allocated, iterator offset
        f.length(b)                                     # managed object count
        f.length(b); f.length(b); f.length(b); f.length(b)
        self.width = b.u(2)
        self.start = f.length(b)
        self.max_direct = f.length(b)
        self.max_bits = b.u(2)
        b.u(2)                                          # starting rows
        self.root = f.addr(b)
        self.rows = b.u(2)
        self.filtered = filt_len > 0
        if self.filtered:
            raise H5Error("filtered fractal heaps are not supported")
        self.off_size = (self.max_bits + 7) // 8
        self.len_size = min((_bitlen(self.max_direct) + 7) // 8, (_bitlen(self.max_obj) + 7) // 8)
        self.checksum = bool(self.flags & 2)
        self.addr = addr
        self.max_direct_rows = _bitlen(self.max_direct) - _bitlen(self.start) + 2

    def get(self, hid):
        kind = (hid[0] >> 4) & 3
        if kind != 0:
            raise H5Error("only managed fractal heap objects are supported")
        b = _Buf(hid, 1)
        off, ln = b.u(self.off_size), b.u(self.len_size)
        if self.rows == 0:
            return self._from_direct(self.root, 0, off, ln)
        return self._from_indirect(self.root, 0, self.rows, off, ln)

    def _from_direct(self, addr, block_off, off, ln):
        return self.f.read(addr + (off - block_off), ln)

    def _block_size(self, row):
        return self.start if row < 2 else self.start << (row - 1)

    def _from_indirect(self, addr, block_off, nrows, off, ln):
        f = self.f
        hdr = 4 + 1 + f.so + self.off_size
        ndirect = min(nrows, self.max_direct_rows) * self.width
        nindirect = max(0, nrows - self.max_direct_rows) * self.width
        d = f.read(addr, hdr + (ndirect + nindirect) * f.so)
        if d[:4] != b"FHIB":
            raise H5Error("bad fractal heap indirect block")
        b = _Buf(d, hdr)
        children = [f.addr(b) for _ in range(ndirect + nindirect)]
        pos = block_off
        k = 0
        for row in range(nrows):
            size = self._block_size(row)
            for _ in range(self.width):
                if pos <= off < pos + size:
                    child = children[k]
                    if row < self.max_direct_rows:
                        return self._from_direct(child, pos, off, ln)
                    sub_rows = _bitlen(size) - _bitlen(self.start * self.width) + 1
                    return self._from_indirect(child, pos, sub_rows, off, ln)
                pos += size
                k += 1
        raise H5Error("fractal heap offset %d not found" % off)


def _btree2_records(f, addr):
    d = f.read(addr, 64)
    if d[:4] != b"BTHD":
        raise H5Error("bad v2 B-tree header")
    b = _Buf(d, 5)
    b.u(1)
    node_size, rec_size, depth = b.u(4), b.u(2), b.u(2)
    b.skip(2)
    root, nroot = f.addr(b), b.u(2)
    f.length(b)
    if root == UNDEF:
        return []
    # bytes needed to count the records below a node, per depth
    max_leaf = (node_size - 10) // rec_size
    cum = [max_leaf]
    nrec = [max_leaf]
    for dpt in range(1, depth + 1):
        ptr = f.so + _bytes_for(nrec[-1]) + (_bytes_for(cum[-1]) if dpt > 1 else 0)
        n = (node_size - 10 - ptr) // (rec_size + ptr)
        nrec.append(n)
        cum.append((n + 1) * cum[-1] + n)
    out = []

    def node(a, n, dpt):
        d = f.read(a, node_size)
        b = _Buf(d, 6)
        recs = [b.raw(rec_size) for _ in range(n)]
        if dpt == 0:
            out.extend(recs)
            return
        kids = []
        for _ in range(n + 1):
            ca = f.addr(b)
            cn = b.u(_bytes_for(nrec[dpt - 1]))
            if dpt > 1:
                b.u(_bytes_for(cum[dpt - 1]))
            kids.append((ca, cn))
        for i, (ca, cn) in enumerate(kids):
            node(ca, cn, dpt - 1)
            if i < n:
                out.append(recs[i])

    node(root, nroot, depth)
    return out


# ---------------------------------------------------------------------- helpers

def _prod(xs):
    p = 1
    for x in xs:
        p *= x
    return p


def _strides(shape):
    s, acc = [], 1
    for n in reversed(shape):
        s.append(acc)
        acc *= n
    return list(reversed(s))


def _iter_index(lo, hi):
    if not lo:
        yield []
        return
    idx = list(lo)
    while True:
        yield list(idx)
        d = len(idx) - 1
        while d >= 0:
            idx[d] += 1
            if idx[d] < hi[d]:
                break
            idx[d] = lo[d]
            d -= 1
        if d < 0:
            return


def _unshuffle(data, size):
    if size <= 1:
        return data
    n = len(data) // size
    out = bytearray(len(data))
    for k in range(size):
        out[k:n * size:size] = data[k * n:(k + 1) * n]
    out[n * size:] = data[n * size:]
    return bytes(out)


def _bitlen(n):
    return max(1, int(n).bit_length())


def _bytes_for(n):
    return max(1, (int(n).bit_length() + 7) // 8)


def _decode_simple(dt, data, n):
    if dt.cls == 0:
        vals = [int.from_bytes(data[i * dt.size:(i + 1) * dt.size], "little" if dt.order == "<" else "big", signed=dt.signed) for i in range(n)]
    elif dt.cls == 1:
        fmt = {4: "f", 8: "d", 2: "e"}[dt.size]
        vals = list(struct.unpack((dt.order) + fmt * n, data[:n * dt.size]))
    elif dt.cls == 3:
        vals = [data[i * dt.size:(i + 1) * dt.size].rstrip(b"\0 ").decode("utf-8", "replace") for i in range(n)]
    else:
        return None
    return vals[0] if n == 1 else vals
