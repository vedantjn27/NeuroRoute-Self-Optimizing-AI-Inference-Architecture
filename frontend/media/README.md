# NeuroRoute media

Original assets live in this directory. Browser-ready assets live in `../public/media`.

The neural core is adapted from [Alien neuron network core by 3dhdscan](https://sketchfab.com/3d-models/alien-neuron-network-core-9b1af8411cf94819af3c60fef1ab6c36), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). NeuroRoute recolors, centers, and reduces the mesh. Show this credit in the eventual frontend footer or credits view.

The GLB contains geometry and materials, with no baked animation. The frontend can rotate it on pointer drag and animate camera, position, light, and signal effects in response to scroll. The smaller mobile GLB retains this interactivity. Use the posters when WebGL is unavailable or reduced motion is requested.

Rebuild with Blender 4, Python with Pillow, and FFmpeg:

```text
blender --background --python frontend/scripts/prepare_neural_core.py
python frontend/scripts/prepare_images.py
python frontend/scripts/prepare_video.py
```

If FFmpeg is not on `PATH`, pass `--ffmpeg` with its executable path to `prepare_video.py`. Run these commands from the project root. The image step depends on the Blender preview output.
