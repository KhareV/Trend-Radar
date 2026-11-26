"""Walk-forward study over a WIDER feature set than the price features (sector, delivery and earnings columns): the same rank normalisation, matured-label training and learners as `longrun.Study`, with the columns
and the columns whose missing values are replaced by the neutral rank 0 given explicitly. Used by the prospective earnings candidate (earnshadow.py); the research runners keep their own subclasses."""
from __future__ import annotations

import numpy as np

from . import longrun as LR
from . import panelfeat as PF


class FeatureStudy(LR.Study):
    def __init__(self, p, feat, stage, stage_end, cols: tuple[str, ...], fill_neutral: tuple[str, ...] = ()):
        self.cols, self.fill_neutral = tuple(cols), tuple(fill_neutral)
        super().__init__(p, feat, stage, stage_end)

    def origin(self, i: int):
        if i not in self.cache:
            M = np.stack([self.feat["X"][k][:, i] for k in self.cols], axis=1)
            mask = self.feat["eligible"][:, i].copy()
            Xr = PF.rank_norm_cols(M, mask)
            for k in self.fill_neutral:
                j = self.cols.index(k)
                Xr[mask, j] = np.where(np.isfinite(Xr[mask, j]), Xr[mask, j], 0.0)
            ctx = np.array([self.feat["context"][k][i] for k in PF.CONTEXT])
            self.cache[i] = (np.where(mask)[0], Xr, ctx, self.feat["tv"][:, i])
        return self.cache[i]
