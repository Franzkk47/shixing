"""Fixed-tripod, small displacement model. All coordinates are full-resolution pixel centers."""
import cv2
import numpy as np
from scipy.spatial import cKDTree
from shixing.application.project import Problem


def stars(g, limit=2400, sky=None, snr=6., flat=None):
    # Locate on the 2x reduced image, remeasure centroids on the sampled full grid.
    h,w = g.shape
    small = cv2.resize(g, (w//2, h//2), interpolation=cv2.INTER_AREA)
    if flat is not None:
        small /= flat
    hp = cv2.GaussianBlur(small, (5,5), .8) - cv2.GaussianBlur(small, (17,17), 2.8)
    sample = hp[::3,::3]
    if sky is not None:
        allowed = cv2.resize(sky.astype("uint8",copy=False),(w//2,h//2),interpolation=cv2.INTER_NEAREST)>0
        sample = sample[allowed[::3,::3]]
        if not sample.size:
            raise Problem("INSUFFICIENT_STARS","没有可用的天空区域。")
        hp[~allowed] = 0
    sigma = 1.4826 * np.median(np.abs(sample - np.median(sample)))
    y,x = np.where((hp == cv2.dilate(hp, np.ones((7,7), "u1"))) & (hp > max(snr*sigma, 1e-9)))
    k = np.argsort(-hp[y,x])[:limit*2]
    x,y = x[k]*2, y[k]*2
    valid = (x>7)&(y>7)&(x<w-8)&(y<h-8)
    x,y = x[valid],y[valid]
    v,u = np.mgrid[-5:7,-5:7].astype("int32")
    d = (u-.5)**2 + (v-.5)**2
    a = g[y[:,None,None]+v,x[:,None,None]+u].astype("f")
    bg = np.median(a[:,d>24], axis=1)
    z = np.maximum(a-bg[:,None,None], 0) * (d<23)
    z[z < .09*z.max((1,2))[:,None,None]] = 0
    flux = np.maximum(z.sum((1,2)), 1e-10)
    dx = (z*u).sum((1,2))/flux
    dy = (z*v).sum((1,2))/flux
    radius = (z*d).sum((1,2))/flux - (dx-.5)**2 - (dy-.5)**2
    good = (radius>.62)&(radius<10)&(abs(dx-.5)<2.6)&(abs(dy-.5)<2.6)&(a.max((1,2))<.95)
    return np.column_stack([x+dx,y+dy,flux])[good][:limit]


def split(catalog, shape):
    h,w = shape
    cells = (catalog[:,0]*6/w).astype(int) + 6*(catalog[:,1]*4/h).astype(int)
    hold = np.zeros(len(catalog), bool)
    for c in np.unique(cells):
        ix = np.where(cells==c)[0]
        hold[ix[2::5]] = True
    return catalog[~hold], catalog[hold]


def fit(train, source, shape=None):
    if min(len(train),len(source))<60:
        raise Problem("INSUFFICIENT_STARS", "有效星点不足，无法可靠配准。")
    a, b = train[:,:2], source[:,:2]
    tree = cKDTree(b)
    pred = a.copy()
    if shape and np.count_nonzero(tree.query(pred)[0]<16)<.48*len(a):
        seed=seed_similarity(a,b,*shape[::-1],allow_arbitrary_rotation=False)
        if seed is not None:
            pred=_apply_homography(seed,a)
    for radius in (55,25,12,5,2.5):
        dist, idx = tree.query(pred)
        keep = (dist<radius) & (cKDTree(pred).query(b[idx])[1]==np.arange(len(a)))
        if keep.sum()<50:
            raise Problem("INSUFFICIENT_STARS","匹配星点不足，请改选较短的固定机位序列。")
        matrix, mask = cv2.findHomography(a[keep], b[idx[keep]], cv2.RANSAC, max(1., radius*.24))
        if matrix is None or mask.sum()<40:
            raise Problem("ALIGNMENT_FAILED","无法估计稳定的星场映射。")
        pred = cv2.perspectiveTransform(a[:,None,:],matrix)[:,0]
    err = np.linalg.norm(pred-b[idx],axis=1)
    use = keep & (err<1.5)
    if use.sum() < 50:
        raise Problem("ALIGNMENT_FAILED","配准内点不足。")
    gain = float(np.median(train[use,2]/source[idx[use],2]))
    if not .67 < gain < 1.5:
        raise Problem("PHOTOMETRY_FAILED","星点通量比异常，请复核曝光。")
    if shape is None:
        return matrix,gain,float(np.median(err[keep]))
    # StarFlow V2 cubic residual in inverse sampling coordinates. Never fit held stars.
    basis=_cubic_basis(a,*shape[::-1])
    poly=np.zeros((10,2))
    for radius in (3.,2.,1.5,1.1):
        distance,j=tree.query(pred+basis@poly)
        selected=distance<radius
        if selected.sum()<80:
            break
        A=basis[selected]
        poly=np.linalg.solve(A.T@A+.005*np.eye(10),A.T@(b[j[selected]]-pred[selected]))
    return matrix,gain,float(np.median(tree.query(pred[keep]+basis[keep]@poly)[0])),poly


def remap(rgb, matrix, poly=None):
    h,w = rgb.shape[:2]
    mx, my = np.empty((2,h,w), "f")
    x = np.arange(w,dtype="float64")
    for i in range(0,h,192):
        y = np.arange(i,min(i+192,h))[:,None]
        den = matrix[2,0]*x+matrix[2,1]*y+matrix[2,2]
        for out,coef in zip((mx,my),matrix):
            out[i:i+len(y)] = (coef[0]*x+coef[1]*y+coef[2])/den
    if poly is not None:
        # Evaluate the smooth residual on a compact grid with pixel-center scaling.
        u,v=np.meshgrid((np.arange(192)+.5)*w/192-.5,(np.arange(128)+.5)*h/128-.5)
        delta=(_cubic_basis(np.column_stack([u.ravel(),v.ravel()]),w,h)@poly).reshape(128,192,2)
        for j,dest in enumerate((mx,my)):
            dest+=cv2.resize(delta[...,j].astype("f"),(w,h))
    valid = (mx>=1)&(mx<w-2)&(my>=1)&(my<h-2)
    return cv2.remap(rgb,mx,my,cv2.INTER_CUBIC), valid


def measure(held, warped, valid, train_error, sky=None, flat=None):
    h,w = valid.shape
    x,y = np.rint(held[:,:2]).astype(int).T
    test = held[valid[y,x]]
    found = stars(warped[:,:,1],limit=4000,sky=sky,snr=5.,flat=flat)
    if not len(found) or len(test)<50:
        raise Problem("INSUFFICIENT_STARS","视场内的留出星不足，已阻止成片。")
    dist,j = cKDTree(found[:,:2]).query(test[:,:2])
    paired = (dist<8)&(cKDTree(test[:,:2]).query(found[j,:2])[1]==np.arange(len(test)))
    if not paired.any():
        raise Problem("ALIGNMENT_FAILED","留出集没有匹配星。")
    cells = (test[:,0]*4/w).astype(int)+4*(test[:,1]*3/h).astype(int)
    regions = {str(c):dict(n=int((cells==c).sum()), matched=int(((cells==c)&paired).sum()),
                    median=float(np.median(dist[(cells==c)&paired])) if ((cells==c)&paired).any() else None)
               for c in np.unique(cells)}
    return dict(held=len(held), in_view=len(test), matched=int(paired.sum()),
                unmatched=int((~paired).sum()), rate=float(paired.mean()), train_median=train_error,
                median=float(np.median(dist[paired])), p90=float(np.percentile(dist[paired],90)),
                regions=regions)
# StarFlow V2 register.py
from typing import Optional, Dict, Tuple, List
def _cubic_basis(xy: np.ndarray, w: float, h: float) -> np.ndarray:
    """10-term normalized 2D cubic polynomial basis."""
    x = (xy[:, 0] - 0.5 * w) / (0.5 * max(w, h))
    y = (xy[:, 1] - 0.5 * h) / (0.5 * max(w, h))
    return np.column_stack(
        [
            np.ones_like(x),
            x,
            y,
            x * x,
            x * y,
            y * y,
            x * x * x,
            x * x * y,
            x * y * y,
            y * y * y,
        ]
    )


def _apply_homography(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = np.column_stack([pts, np.ones(len(pts), dtype=np.float64)])
    q = p @ H.T
    z = np.where(np.abs(q[:, 2:3]) < 1e-9, 1e-9, q[:, 2:3])
    return q[:, :2] / z


def seed_similarity(
    src_xy: np.ndarray,
    ref_xy: np.ndarray,
    ref_w: int,
    ref_h: int,
    allow_arbitrary_rotation: bool = True,
) -> Optional[np.ndarray]:
    """Scale- & rotation-invariant complex-ratio star-pair similarity voting.

    Adapted from Codex's MeteorLab `seed()` and generalized to support full 360 deg
    rotations (so horizontal and vertical frames cross-register seamlessly!).
    Returns initial 3x3 similarity homography (src -> ref) or None.
    """
    n_src = min(len(src_xy), 45)
    n_ref = min(len(ref_xy), 55)
    if n_src < 8 or n_ref < 8:
        return None

    scale_dim = float(max(ref_w, ref_h))
    min_d = 0.04 * scale_dim
    max_d = 0.55 * scale_dim
    tol = 0.0085 * scale_dim

    a = src_xy[:n_src, 0] + 1j * src_xy[:n_src, 1]
    b = ref_xy[:n_ref, 0] + 1j * ref_xy[:n_ref, 1]

    # Pairs in src and ref
    ia, ja = np.triu_indices(n_src, k=1)
    va = a[ja] - a[ia]
    da = np.abs(va)
    ma = (da >= min_d) & (da <= max_d)
    ia, ja, va = ia[ma], ja[ma], va[ma]
    # Also include reversed direction for orientation-free matching
    u_src = np.concatenate([a[ia], a[ja]])
    v_src = np.concatenate([va, -va])

    ib, jb = np.triu_indices(n_ref, k=1)
    vb = b[jb] - b[ib]
    db = np.abs(vb)
    mb = (db >= min_d) & (db <= max_d)
    ib, jb, vb = ib[mb], jb[mb], vb[mb]
    u_ref = b[ib]
    v_ref = vb

    if len(v_src) == 0 or len(v_ref) == 0:
        return None

    # Sort ref pairs by baseline length for fast scale-band matching
    len_src = np.abs(v_src)
    len_ref = np.abs(v_ref)

    tree_ref = cKDTree(ref_xy[: min(len(ref_xy), 110)])
    eval_src = src_xy[: min(len(src_xy), 70)]
    eval_c = eval_src[:, 0] + 1j * eval_src[:, 1]

    # Sample top candidate pair matches (scale ratio in [0.85, 1.18])
    best_score = -1.0
    best_r = None
    best_t = None

    # Vectorized over ref pairs against compatible src pairs
    order_ref = np.argsort(len_ref)
    len_ref_s = len_ref[order_ref]
    u_ref_s = u_ref[order_ref]
    v_ref_s = v_ref[order_ref]

    # Vote in (log_scale, angle, tx, ty) coarse accumulator first for O(1) verification
    # Keep brightest 260 src pairs & 320 ref pairs so runtime is < 0.05s
    max_p_src = min(len(v_src), 320)
    max_p_ref = min(len(v_ref_s), 360)
    # Pick pairs with lowest indices (brightest stars)
    idx_s = np.arange(max_p_src)
    u_s = u_src[idx_s]
    v_s = v_src[idx_s]
    ls = np.abs(v_s)

    votes: Dict[Tuple[int, int, int], List[Tuple[complex, complex]]] = {}
    angle_bin = 0.045  # ~2.6 deg
    shift_bin = max(12.0, 0.012 * scale_dim)

    for k in range(max_p_ref):
        lr = len_ref_s[k]
        lo = np.searchsorted(ls, lr * 0.86) if False else None
        # Direct mask since max_p_src <= 320 is tiny
        ok = (ls >= lr * 0.86) & (ls <= lr * 1.16)
        if not np.any(ok):
            continue
        r_vals = v_ref_s[k] / v_s[ok]
        if not allow_arbitrary_rotation:
            ang = np.abs(np.angle(r_vals))
            ok_ang = ang < 0.5
            if not np.any(ok_ang):
                continue
            r_vals = r_vals[ok_ang]
            u_sub = u_s[ok][ok_ang]
        else:
            u_sub = u_s[ok]
        t_vals = u_ref_s[k] - u_sub * r_vals
        angs = np.angle(r_vals)
        ab = np.round(angs / angle_bin).astype(np.int32)
        txb = np.round(t_vals.real / shift_bin).astype(np.int32)
        tyb = np.round(t_vals.imag / shift_bin).astype(np.int32)
        for a_i, x_i, y_i, rv, tv in zip(ab, txb, tyb, r_vals, t_vals):
            key = (int(a_i), int(x_i), int(y_i))
            lst = votes.get(key)
            if lst is None:
                votes[key] = [(rv, tv)]
            elif len(lst) < 12:
                lst.append((rv, tv))

    if not votes:
        return None

    # Test top 24 voted transform bins directly with KD-tree tent score
    top_bins = sorted(votes.values(), key=len, reverse=True)[:24]
    for bin_list in top_bins:
        r_med = complex(
            np.median([x[0].real for x in bin_list]),
            np.median([x[0].imag for x in bin_list]),
        )
        t_med = complex(
            np.median([x[1].real for x in bin_list]),
            np.median([x[1].imag for x in bin_list]),
        )
        mapped = eval_c * r_med + t_med
        pts = np.column_stack([mapped.real, mapped.imag])
        dists, _ = tree_ref.query(pts, k=1)
        score = float(np.maximum(0.0, 1.0 - dists / tol).sum())
        if score > best_score:
            best_score = score
            best_r = r_med
            best_t = t_med

    if best_score < 5.0 or best_r is None:
        return None

    c, s = best_r.real, best_r.imag
    H = np.array(
        [
            [c, -s, best_t.real],
            [s, c, best_t.imag],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    return H


