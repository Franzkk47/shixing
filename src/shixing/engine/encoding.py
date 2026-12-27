"""StarFlow V2 export_io display encoders."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageCms
import tifffile as tf

_SRGB_ICC_CACHE = None
_RESAMPLE_LANCZOS = Image.Resampling.LANCZOS
def srgb_icc_bytes() -> bytes:
    """Return a standard sRGB ICC profile as raw bytes (cached)."""
    global _SRGB_ICC_CACHE
    if _SRGB_ICC_CACHE is None:
        profile = ImageCms.createProfile("sRGB")
        _SRGB_ICC_CACHE = ImageCms.ImageCmsProfile(profile).tobytes()
    return _SRGB_ICC_CACHE


def float_to_uint16(img_f32: np.ndarray) -> np.ndarray:
    """Clip float image to [0, 1] and convert to uint16 in [0, 65535]."""
    clipped = np.clip(np.asarray(img_f32, dtype=np.float32), 0.0, 1.0)
    return (clipped * np.float32(65535.0) + np.float32(0.5)).astype(np.uint16)


def float_to_uint8_dithered(img_f32: np.ndarray, seed: int = 42) -> np.ndarray:
    """Clip float image to [0, 1] and convert to uint8 with unbiased [0, 1) dither.

    Uses monochrome luma-broadcast RNG noise scaled to ``1/255`` prior to
    floor-quantization (stochastic rounding) to prevent night-sky banding
    without injecting chroma speckle.
    """
    arr = np.clip(np.asarray(img_f32, dtype=np.float32), 0.0, 1.0)
    rng = np.random.default_rng(seed)
    if arr.ndim == 3:
        dither_shape = (arr.shape[0], arr.shape[1], 1)
    else:
        dither_shape = arr.shape
    dither = rng.random(dither_shape, dtype=np.float32)
    return np.clip(arr * np.float32(255.0) + dither, 0.0, 255.0).astype(np.uint8)


def save_tiff16(path: str | Path, img_f32: np.ndarray, verify: bool = True) -> Path:
    """Save uncompressed 16-bit RGB TIFF with embedded sRGB ICC profile."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arr_u16 = float_to_uint16(img_f32)
    if arr_u16.ndim != 3 or arr_u16.shape[2] != 3:
        raise ValueError(f"save_tiff16 expects HxWx3 RGB array, got shape {arr_u16.shape}")
    tf.imwrite(
        str(out_path),
        arr_u16,
        photometric="rgb",
        iccprofile=srgb_icc_bytes(),
        metadata=None,
    )
    if verify:
        check = tf.memmap(str(out_path), mode="r")
        try:
            if check.shape != arr_u16.shape or check.dtype != np.uint16:
                raise IOError(
                    f"TIFF verify failed for {out_path}: got shape={check.shape}, "
                    f"dtype={check.dtype}, expected shape={arr_u16.shape}, dtype=uint16"
                )
            if not np.array_equal(check, arr_u16):
                raise IOError(f"TIFF pixel verification mismatch for {out_path}")
        finally:
            del check
    return out_path


def save_jpg_dithered(
    path: str | Path,
    img_f32: np.ndarray,
    quality: int = 96,
    seed: int = 42,
    max_edge: int | None = None,
) -> Path:
    """Save 4:4:4 dithered 8-bit sRGB JPEG with optional LANCZOS downscale."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arr_u8 = float_to_uint8_dithered(img_f32, seed=seed)
    im = Image.fromarray(arr_u8, mode="RGB")
    if max_edge is not None and max_edge > 0 and max(im.size) > max_edge:
        w, h = im.size
        scale = float(max_edge) / float(max(w, h))
        new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
        im = im.resize(new_size, _RESAMPLE_LANCZOS)
    im.save(
        str(out_path),
        format="JPEG",
        quality=int(quality),
        subsampling=0,
        icc_profile=srgb_icc_bytes(),
    )
    return out_path




def export(state,folder,out,formats,asset):
    import hashlib
    import json
    from shixing.application.project import save, Problem
    from shixing.contracts.local import uid
    def reject():
        raise Problem("QC_BLOCKED","版本来源、色彩、几何或质检不满足成片条件。")
    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()
    recipe=asset(folder,"recipe.json")
    meta=json.loads(recipe.read_text("utf8"))
    if meta.get("rev")!=state["rev"] or (state.get("recipe_sha256") and digest(recipe)!=state["recipe_sha256"]):
        reject()
    files=[]
    verification={}
    if set(formats)-{"recipe"}:
        if (state.get("encoding")!="sRGB" or state["qc"]["status"]=="fail"
                or not any(c["name"]=="alignment" and c["status"]=="pass" for c in state["qc"]["checks"])
                or any(c["status"]=="fail" for c in state["qc"]["checks"])):
            reject()
        path=asset(folder,"display.npy")
        if digest(path)!=state["display_sha256"]:
            reject()
        x=np.load(path,mmap_mode="r",allow_pickle=False)
        if list(x.shape)!=state["shape"] or x.dtype!=np.float32 or x.shape[-1]!=3 or not np.isfinite(x).all():
            reject()
        verification.update(shape=list(x.shape),color="sRGB",icc=True,display_sha256=state["display_sha256"])
    for fmt in formats:
        if fmt=="recipe":
            p=out/"recipe.json"
            p.write_bytes(recipe.read_bytes())
        elif fmt=="jpg":
            p=save_jpg_dithered(out/"field.jpg",x,quality=97)
            with Image.open(p) as im:
                im.load()
                if im.mode!="RGB" or im.size!=x.shape[1::-1] or im.info.get("icc_profile")!=srgb_icc_bytes():
                    reject()
                err=np.mean(np.abs(np.asarray(im,dtype="f")-x*255))
                if err>3:
                    reject()
                verification.update(jpg_mae_8bit=float(err))
        else:
            p=save_tiff16(out/"field.tif",x,verify=True)
            with tf.TiffFile(p) as tif:
                page=tif.pages[0]
                if page.photometric!=2 or page.tags[34675].value!=srgb_icc_bytes():
                    reject()
            verification.update(dtype="uint16",max_error_codes=0,quantization="floor(float32(x*65535)+0.5)")
        sha="sha256:"+digest(p)
        files.append(dict(asset_id=uid("a",[sha,out.name]),relative_path=out.name+"/"+p.name,format=fmt,digest=sha))
    save(out/"provenance.json",dict(revision_id=state["rev"],stack_id=state["stack"],files=files,verification=verification))
    return dict(files=files,provenance_ref=out.name+"/provenance.json",qc=state["qc"]), "指定版本已导出，未改变版本头。请复核警告与未测项。"
