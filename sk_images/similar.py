# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which pictures look alike: by what the model saw in them (sight.py) and by their fingerprint. Without
the model only copies and nearly equal shots are recognised."""

from . import sight
from .pictures import distance

GROUP = 0.78            # from here on two pictures go in the same group
COPY = 6                # different bits (of 64) between two versions of the same picture


class Similarity:
    def __init__(self, rows, store=None):
        self.rows = list(rows)
        self.numbers = store.get([r["id"] if r["seen"] == 1 else -1 for r in self.rows]) if store and sight.engine() else None

    def _copy(self, a, b):
        return bool(a["print"] and b["print"]) and distance(a["print"], b["print"]) <= COPY

    def like(self, image_id, limit=200):
        """The pictures most similar to one, best first."""
        me = next(n for n, r in enumerate(self.rows) if r["id"] == image_id)
        scores = self.numbers @ self.numbers[me] if self.numbers is not None else [0.0] * len(self.rows)
        found = [(1.0 if self._copy(self.rows[me], r) else float(scores[n]), n)
                 for n, r in enumerate(self.rows) if n != me]
        return [self.rows[n] for s, n in sorted(found, reverse=True)[:limit] if s >= sight.ALIKE]

    def groups(self, cancelled=lambda: False):
        """[(title, [rows])] with at least two pictures, the biggest groups first. Each picture is
        compared with the first one of every group."""
        leaders, members, by_byte = [], [], {}
        if self.numbers is not None:
            import numpy as np
            firsts = np.zeros((64, self.numbers.shape[1]), np.float32)
        for n, row in enumerate(self.rows):
            if cancelled():
                return []
            # fingerprints that differ in up to 6 bits share at least one of their 8 bytes
            bytes_ = [(k, row["print"][k * 2:k * 2 + 2]) for k in range(8)] if row["print"] else []
            where = next((g for b in bytes_ for g in by_byte.get(b, ()) if self._copy(row, leaders[g])), None)
            if where is None and self.numbers is not None and leaders:
                scores = firsts[:len(leaders)] @ self.numbers[n]
                best = int(scores.argmax())
                where = best if scores[best] >= GROUP else None
            if where is not None:
                members[where].append(row)
                continue
            if self.numbers is not None:
                if len(leaders) == len(firsts):
                    firsts = np.concatenate([firsts, np.zeros_like(firsts)])
                firsts[len(leaders)] = self.numbers[n]
            for b in bytes_:
                by_byte.setdefault(b, []).append(len(leaders))
            leaders.append(row)
            members.append([row])
        return sorted(((rs[0]["name"], rs) for rs in members if len(rs) > 1), key=lambda g: -len(g[1]))
