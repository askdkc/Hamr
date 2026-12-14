# Astrally CG Production
Astra uses Astrally to build editable 3D scenes and compare renders with approved artwork.
1. Install Python 3.10+, Blender and FFmpeg.
2. From the repository root, run `python -m pip install .` in a virtual environment.
3. Ask Astra in this checkout to “Run `astrally agent context`, then create a moonlit harbor artboard for my approval.”

## Metal-ready OpenCV on Apple silicon

For GPU-accelerated image orientation and contour matching, use the
[`metal-accel` branch](https://github.com/askdkc/opencv/tree/metal-accel)
of [askdkc/opencv](https://github.com/askdkc/opencv). After installing the
fork with `-DWITH_METAL=ON`, [build and verify the optional Astrally bridge](docs/Metal.md#optional-opencv-metal).
