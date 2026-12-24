# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which pictures look alike. Two things count: what is in them (the tags of the model, the rare ones
more than the common ones) and how they look (fingerprint, colours). Without descriptions only
copies and nearly equal shots are recognised."""

import json
import math

from .pictures import distance

GROUP = 0.62            # from here on two pictures go in the same group
COPY = 6                # different bits (of 64) between two versions of the same picture


class Similarity:
    def __init__(self, rows):
        self.rows = {r["id"]: r for r in rows}
        tags = {i: json.loads(r["tags"]) for i, r in self.rows.items()}
        count = {}
        for ts in tags.values():
            for t in ts:
                count[t] = count.get(t, 0) + 1
        n = len(self.rows) + 1
        self.vectors = {}
        for i, ts in tags.items():
            # the first tags are the most evident things of the picture
            v = {t: math.log(1 + n / count[t]) / (1 + 0.25 * k) for k, t in enumerate(ts)}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1
            self.vectors[i] = {t: x / norm for t, x in v.items()}

    def score(self, a, b):
        """0 (nothing in common) … 1 (the same picture)"""
        ra, rb = self.rows[a], self.rows[b]
        if ra["print"] and rb["print"] and distance(ra["print"], rb["print"]) <= COPY:
            return 1.0
        va, vb = self.vectors[a], self.vectors[b]
        if len(vb) < len(va):
            va, vb = vb, va
        same = sum(x * vb.get(t, 0) for t, x in va.items())
        if not same:
            return 0.0
        ca, cb = ra["colours"], rb["colours"]
        look = 1 - sum(abs(x - y) for x, y in zip(ca, cb)) / (255 * len(ca)) if ca and len(ca) == len(cb) else 0
        return 0.75 * same + 0.25 * look

    def like(self, image_id, limit=200):
        """The pictures most similar to one, best first."""
        found = [(self.score(image_id, i), i) for i in self.rows if i != image_id]
        return [self.rows[i] for s, i in sorted(found, reverse=True)[:limit] if s >= 0.3]

    def groups(self, cancelled=lambda: False):
        """[(title, [rows])] with at least two pictures, the biggest groups first. Each picture is
        compared with the first one of every group that shares a tag, or has nearly its fingerprint."""
        leaders, members, by_tag, by_chunk = [], [], {}, {}
        for i, row in self.rows.items():
            if cancelled():
                return []
            # fingerprints that differ in up to 6 bits share at least one of their 8 bytes
            chunks = [(k, row["print"][k * 2:k * 2 + 2]) for k in range(8)] if row["print"] else []
            near = {g for t in self.vectors[i] for g in by_tag.get(t, ())}
            near |= {g for c in chunks for g in by_chunk.get(c, ())}
            best, where = 0.0, None
            for g in near:
                s = self.score(i, leaders[g])
                if s > best:
                    best, where = s, g
            if best >= GROUP:
                members[where].append(i)
                continue
            leaders.append(i)
            members.append([i])
            for t in self.vectors[i]:
                by_tag.setdefault(t, []).append(len(leaders) - 1)
            for c in chunks:
                by_chunk.setdefault(c, []).append(len(leaders) - 1)
        out = []
        for ids in members:
            if len(ids) < 2:
                continue
            common = {}
            for i in ids:
                for t, x in self.vectors[i].items():
                    common[t] = common.get(t, 0) + x
            top = [t for t, _x in sorted(common.items(), key=lambda kv: -kv[1])[:2]]
            out.append((", ".join(top) or "Copies", [self.rows[i] for i in ids]))
        return sorted(out, key=lambda g: -len(g[1]))
