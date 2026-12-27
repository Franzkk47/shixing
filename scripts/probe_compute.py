"""Independent optional-dependency probe. Only generated pixels, no user inputs."""
import platform
from pathlib import Path
from tempfile import TemporaryDirectory
from importlib.metadata import version
import cv2
import exifread
import numpy as np
import rawpy
import tifffile
from PIL import Image, ImageCms
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

print(platform.machine(), platform.python_version(), "LibRaw", rawpy.libraw_version)
for pkg in "numpy scipy rawpy opencv-python-headless pillow exifread tifffile".split():
    print(pkg, version(pkg))

with TemporaryDirectory(prefix="拾星 合成 ") as temp:
    folder = Path(temp)
    mosaic = np.arange(256 * 256, dtype=np.uint16).reshape(256, 256)
    signed = mosaic.astype("f") - 512
    assert map_coordinates(signed, [[0], [0]], order=1)[0] == -512
    assert cKDTree([[1, 2]]).query([1, 2])[0] == 0
    assert cv2.filter2D(signed, -1, np.ones((1, 1), "f"))[0, 0] == -512
    print("signed, scipy, cv2 OK")
    jpg = folder / "方向 样本.JpG"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (32, 16)).save(jpg, exif=exif)
    with jpg.open("rb") as stream:
        assert exifread.process_file(stream)["Image Orientation"].values == [6]
    assert cv2.imdecode(np.fromfile(jpg, dtype="u1"), cv2.IMREAD_COLOR).size == 32 * 16 * 3
    print("JPEG, EXIF OK")
    tif = folder / "位深 测试.TiF"
    rgb = np.repeat(mosaic[:, :, None], 3, axis=2)
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    tifffile.imwrite(tif, rgb, photometric="rgb", iccprofile=icc)
    with tifffile.TiffFile(tif) as tf:
        assert tf.pages[0].tags[34675].value == icc
        assert tf.pages[0].dtype == np.uint16 and np.array_equal(tf.asarray(), rgb)
    print("TIFF16 + ICC OK")
    dng = folder / "合成 格点.DnG"
    tags = [(50706, "B", 4, (1, 4, 0, 0)), (50707, "B", 4, (1, 1, 0, 0)),
            (50708, "s", 0, "Synthetic"), (33421, "H", 2, (2, 2)),
            (33422, "B", 4, (0, 1, 1, 2)), (50717, "I", 1, 65535),
            (50778, "H", 1, 21),
            (50721, "2i", 9, tuple(v for i in range(9) for v in (int(i % 4 == 0), 1)))]
    tifffile.imwrite(dng, mosaic, photometric=32803, metadata=None,
                     extratags=[(*tag, False) for tag in tags])
    with rawpy.imread(str(dng)) as raw:
        assert np.array_equal(raw.raw_image_visible, mosaic)
        print("LibRaw synthetic DNG mosaic OK", raw.raw_pattern)
