// Render a paused Three.js subject pass at the existing camera and pixel scale.
// The caller selects visible objects and resumes normal drawing after capture.
export async function captureSubject(renderer, scene, camera, width, height) {
  if (!renderer.isWebGLRenderer || !scene.isScene || !camera.isCamera) {
    throw new Error("Expected a Three.js WebGLRenderer, scene and camera");
  }
  const canvas = renderer.domElement;
  const gl = renderer.getContext();
  if (!gl.getContextAttributes()?.alpha || typeof canvas.toBlob !== "function") {
    throw new Error("Use an alpha-enabled HTML canvas");
  }
  if (gl.drawingBufferWidth !== width || gl.drawingBufferHeight !== height ||
      canvas.width !== width || canvas.height !== height || width <= 0 || height <= 0) {
    throw new Error("Match the drawing buffer to the registered artwork dimensions");
  }
  if (renderer.getRenderTarget() || renderer.getScissorTest() || renderer.xr.isPresenting ||
      !renderer.autoClear || !renderer.autoClearColor || !renderer.autoClearDepth) {
    throw new Error("Use the default full-frame canvas with automatic colour and depth clear");
  }

  const background = scene.background;
  const alpha = renderer.getClearAlpha();
  try {
    scene.background = null;
    renderer.setClearAlpha(0);
    renderer.render(scene, camera);
    const registration = {
      width, height,
      cameraWorld: camera.matrixWorld.toArray(),
      projection: camera.projectionMatrix.toArray(),
      outputColorSpace: renderer.outputColorSpace,
      toneMapping: renderer.toneMapping,
      exposure: renderer.toneMappingExposure,
    };
    // Snapshot before returning control to the render loop.
    return new Promise((resolve, reject) => {
      canvas.toBlob(png => {
        if (png) resolve({ png, registration });
        else reject(new Error("PNG export failed"));
      }, "image/png");
    });
  } finally {
    scene.background = background;
    renderer.setClearAlpha(alpha);
  }
}
