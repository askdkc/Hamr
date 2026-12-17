# 360° turntable to editable 3D face and bust

## Astrally production routing

Use the supplied prompt below for an approved face/head/bust reconstruction
with a genuine turntable reference. Retain the full visible subject if the
input is full-body. This is not the default for a single drawing, anime
art-direction work or a moving performance. Continue those with the existing
portrait/character workflow; mark unobserved views as unknown rather than
generating replacement angles. Keep the approval and review gates in force.

Astra owns the editable model and the visual decisions. On Apple Silicon,
continue with the available local Blender/Metal path for calibration,
sculpting, atlas baking and matched geometry passes. The CUDA setup described
below is a reference configuration, not evidence that HumanOrbit runs on
Metal/MPS. Do not silently substitute another generative model. Use the
HumanOrbit reconstruction-only route or ImageGen guide edits only when their
specific use for the task is approved, compatible and available. Review
dependencies and model terms before use, and do not upload subject imagery
or crops to external services without permission. Nothing is installed,
downloaded or executed by reading this prompt.

If generated guides are unavailable or disallowed, continue with real
references and measured Blender passes. Keep the same local refinement and
reopen-and-compare checks. Label guide-derived details as inferred unless
corroborated by the recorded views. Test registration on additional real
views not used for fitting where coverage allows. Normal/depth guides are
not geometric ground truth. Re-render with textures and normal maps turned
off so eyelids, nostrils, lip relief and hair ridges must survive in the mesh.

## Supplied prompt (unmodified text, code fence removed)

By @alexfredo87 https://x.com/alexfredo87

Prompt :
Use the 360° turntable video attached to this message to build and deliver a high-detail, textured 3D head and bust. Work as a coding agent with access to the files, a terminal, GPU tools and ImageGen image editing. Execute the pipeline, inspect the actual renders, correct defects and give me the finished files. Use the attached video as the only required creative input. Find it automatically. If it shows a full person, keep the full visible subject and apply the portrait refinements locally.

Use ONLY the “3D Human Reconstruction” section of HumanOrbit
https://github.com/otiek/HumanOrbit#3d-human-reconstruction

The input already contains the orbit. Never run orbit generation, generate replacement angles, install the video-generation stack or download Wan, orbit LoRAs or LightX2V. Do not run full_script.sh. Use ImageGen only for the local technical map edits and any necessary texture repair described below. Keep the source video intact. Use a new project directory, cache each stage and preserve separate base, face-HD and final-HD versions.

1. Prepare the reconstruction environment

Inspect the OS, CUDA GPU, VRAM, RAM, disk space, Python, compiler and Blender. Use an isolated environment. Read the upstream reconstruction scripts and their loaders. For reproducibility, prefer HumanOrbit commit 7671e47ae1156ca442d467d9068230fc7044e7a1. The relevant folders are vggt, NormalCrafter and continuous-remeshing. Inspect requirements_recon.txt and use compatible versions of PyTorch, nvdiffrast, PyCOLMAP, PyMeshLab, FFmpeg and the other reconstruction dependencies.

The reference run used a 16 GB NVIDIA GPU on Windows, Python 3.11, PyTorch 2.8.0 with CUDA 12.8, torchvision 0.23.0, PyCOLMAP 3.11.1 and Blender 4.5. Adapt the build to this machine. If torch-scatter cannot be installed, implement its required reductions using equivalent native PyTorch operations and verify the results. Fetch the necessary reconstruction weights from the official sources.

https://huggingface.co/facebook/VGGT-1B
https://huggingface.co/facebook/VGGSfM
https://huggingface.co/Yanrui95/NormalCrafter

If a reference code ZIP accompanies this prompt, use its scripts and installation notes as implementation examples. Otherwise write the necessary adapters and refinement scripts yourself from these instructions. Recompute all paths, frame IDs, cameras, crop boxes, landmarks, visibility tests, masks and displacement scales for this video. Never copy coordinates, appearance or hairstyles from another portrait.

2. Prepare real observations

Inspect the whole clip. Select one consistent revolution of a mostly static subject. A stationary camera and a rotating subject are also valid. A panoramic video shot from one fixed viewpoint may lack the parallax needed for this task. Report missing coverage honestly.

Start with approximately 36 sharp views distributed evenly by angle, excluding a duplicated last frame. Choose the best frontal view as index zero and preserve cyclic order. Remove blurred frames, shape changes and duplicates while keeping both profiles and the back. Save original frame indices. Extract consistent foreground masks using chroma key or background subtraction when suitable, otherwise use temporally consistent segmentation. Preserve ears, hair, thin strands, accessories and shoulders. Inspect a contact sheet of RGB frames and masks. Use one shared square crop around the union of masks with about 10% margin. Record all resize transforms.

For the upstream file loaders, prepare this layout under a dedicated absolute dataset root with one subject subfolder. All images and masks must have matching zero-based numeric names such as 000.png. The video below must contain exactly the same sampled views, dimensions and order.

<root>/<subject>/orbit/images_original/
<root>/<subject>/orbit/images_segmented/
<root>/<subject>/orbit/masks/
<root>/<subject>/orbit/results_original.mp4

Use original RGB, white-background masked RGB, and binary masks with white foreground respectively. Verify that no loader silently changes frame count, frame rate or indexing. Direct lossless array adapters are also suitable. Pass the dataset root to the upstream entry points, running each from its own directory.

3. Reconstruct the base surface

Use these upstream stages or call their underlying components through memory-efficient adapters.

• vggt/run_vggt_colmap_ba_uniform.py --input_dir <root>
  Estimate intrinsics, poses, relative depth and confidence with VGGT at 518 × 518. Refine uniformly sampled tracks using VGGSfM and robust PyCOLMAP bundle adjustment. Check camera order, orbit coverage, reprojection errors and silhouette overlays. Retain the exact source IDs of registered views throughout.

• NormalCrafter/run_directory.py --input-dir <root>
  Estimate consistent camera-space normals from the sampled RGB frames. Keep lossless arrays or PNGs before video compression when possible. Restore crop offsets. Validate axis signs against a visible profile. Convert normals to world space with the calibrated rotations and the appropriate camera convention.

• continuous-remeshing/reconstruct_mesh.py --input_dir <root>
  Fuse reliable oriented points, initialize with screened Poisson reconstruction and use HumanOrbit continuous remeshing with nvdiffrast to fit the visible normals and silhouettes. Check winding. Start near 100–110 iterations and inspect progress. Close unintended holes and the cut base of a bust, remove isolated debris, preserve genuine openings and refine surface detail against the views again. Save this base mesh.

Run GPU-heavy stages in separate processes. For limited VRAM, use supported mixed precision, load only required model components and offload between stages. Reference settings include NormalCrafter windows of 10 frames with step 6 and decode chunks of 3, plus rotating optimization batches of up to 12 views. Reduce batches first, then reduce views toward 24 if necessary. Keep coverage around the entire head.

Unwrap with xatlas or equivalent. Bake a 3072 × 3072 or higher color atlas from the original RGB views using depth-tested visibility, viewing angle, sharpness and distance from mask boundaries. Prefer the sharp frontal view for the central face. Pad UV islands and inspect seams. Save a textured base GLB before adding detail.

4. Create local ImageGen guides

This is a custom refinement stage after HumanOrbit. Render matched RGB, camera-space normal, linear camera-depth, mask and visibility passes from the base mesh. Retain floating-point depths and the exact camera and crop transforms. Use a calibrated frontal close-up for the face. Then use both profiles, the back, an overhead projection and extra views of long hair where relevant. The overhead view is a rendering of the mesh. Flag any area unseen by the video as inferred.

Use ImageGen in reference-image edit mode. Inspect the input crops and generated outputs. Make the following edits yourself within this task. Adapt the wording to the actual subject. Keep normal and depth images separate for the face. For paired regions, a precisely aligned 2 × 2 atlas with normals above corresponding depths is acceptable if registration is verified. Save every accepted guide and exact edit prompt.

FACE NORMAL EDIT — Supply the rendered normal crop and the aligned color reference.

“Refine image 1 as a technical camera-space normal map. Image 2 specifies the identity and exact feature positions. Preserve crop, pose, proportions, expression, asymmetry and smooth underlying gradients. Define visible eyelid margins and folds, eye corners, nose wings, nostril rims, philtrum, lip contours and fine lip grooves. Keep eyeballs smooth. No painted pupils, makeup, skin color, lighting, shadows, text or outlines. Encode RGB as XYZ with positive X right, positive Y up and positive Z toward the camera. A front-facing normal is RGB 128,128,255. Return only the aligned normal map.”

FACE DEPTH EDIT — Supply the rendered linear depth crop, matching RGB and accepted normal guide.

“Refine the grayscale axial depth in image 1. Match the exact feature positions of image 2 and the fine relief of image 3. Preserve the broad depth gradients, expression, silhouette and framing. Define the same eyelid folds, nostril openings and lip volumes where visible. Nearer surfaces are brighter, farther surfaces darker. Preserve the background mask. No shading, ambient occlusion, outlines, albedo, iris patterns or text. Return only a smooth grayscale depth pass.”

Save and inspect the face-HD geometry after applying section 5. Use it as the new reference for the following regions. Protect the central face from subsequent edits.

EAR EDIT — Use separate left and right profile crops. Supply corresponding geometry passes and RGB references. Repeat the normal and depth edits with this regional instruction.

“Preserve this ear's orientation, proportions, attachment, occlusion and accessories. Define the rolled helix, branching antihelix, recessed concha, tragus, notch and soft lobule where supported by the reference. Keep natural cartilage thickness. Do not mirror the opposite ear or invent hidden anatomy. Match the two technical passes exactly.”

HAIR EDIT — Use both profiles, back, crown and isolated long locks from several directions as applicable. Repeat the normal and depth edits with this regional instruction.

“Preserve the exact hairstyle, outer silhouette, hairline, part, accessories and visible direction of the locks. Sculpt broad flowing groups first, then narrower tapered ridges and grooves following the real strand flow. Match raised ridges and recessed grooves across both maps. Keep skin, ears and clothing unchanged. Avoid random noise, repeated comb patterns, highlights and new accessories.”

If the crown or another region truly lacks color coverage, first try other real frames. For remaining gaps, use a separate masked ImageGen color repair. Ask it to extend only the surrounding color and strand flow into the missing region. Reproject only the feathered repair into the UV atlas. Preserve all supported texture and label inferred areas.

5. Transfer the maps into actual geometry

ImageGen guides can drift and have no reliable metric scale. Use the calibrated base as the authority for identity, silhouette and overall volume. Follow this procedure for the face first, then for both ears and the full hairstyle.

a. Register each generated pass back to its original projection using landmarks and edge correspondences. Inspect overlays at the eyelids, nostrils, lips, ear rims, hair part and ties. Correct small shifts with a regularized thin-plate spline or equivalent warp anchored at crop borders. Reorient normals for any coordinate changes and renormalize them. Reject inconsistent guides or regenerate tighter crops. Keep the original geometry in unreliable regions.

b. Decode normals as normalize(2 × RGB / 255 − 1). In a local orthographic crop with image rows increasing downward and height positive toward the camera, compute slopes p = −nx / max(nz, 0.48) and q = ny / max(nz, 0.48). Integrate them by masked Poisson least squares or a regularized Fourier solver to obtain a height field. Use perspective-correct slopes or locally orthographic reprojection for perspective cameras. Apply the same calculation to the base normals.

c. Remove low frequencies from both signals. Let B(h) = Gaussian(h, small sigma) − Gaussian(h, large sigma). Start with sigmas near 1–2 and 10–25 pixels on a roughly 500–900 pixel crop and scale with resolution. Fit the generated depth to the local base depth range using robust statistics, keeping the near-bright sign. Convert both signals to compatible local units. Start with a conservative blend of B(guided height) − B(base height) and B(guided depth) − B(base depth). Favor details supported by both. Feather masks, downweight grazing angles and reject background and occlusion boundaries. Soft-limit the result with a bounded function such as tanh and tune it against neutral renders.

d. Adaptively subdivide around the eyes, lips, nostrils, ear folds and hair grooves. Split shared geometry edges consistently across UV seams. A few million triangles may be useful for a detailed bust if resources permit. Sample displacement only at visible vertices using a depth-buffer test. For a frontal perspective face, move vertices along the calibrated camera rays to preserve projection. For each ear, use the corresponding profile direction. Fuse hair views as a normalized weighted average using visibility, mask confidence and max(0, normal · direction_to_camera)^4, then displace along smoothed surface normals. Convert pixel heights to mesh units using the local camera scale. Do not accumulate the same relief multiple times.

e. Preserve the face-HD coordinates outside the new ear and hair masks. Check for spikes, flipped triangles and self-intersections. Reduce displacement and smooth locally where needed. Recompute final normals and depth from the edited mesh. The new folds and locks must remain visible with all textures and material normal maps disabled.

6. Verify and deliver

Reload the exported models. Check finite coordinates, orientation, UVs, textures, unintended openings, non-manifold edges and self-intersections. Account for duplicate vertices at GLB UV seams during topology checks. Inspect the front, each profile, back and crown. Compare both ears, face and hair before and after with identical cameras and neutral clay lighting. Check that the central face stayed fixed during ear and hair refinement. Correct issues and retest. Report measured results, remaining defects and inferred surfaces. Treat physical scale as unknown unless a real measurement is supplied.

Deliver organized, clearly named files and direct links to the best outputs.

• Self-contained textured GLB, vertex-colored PLY, UV color PNG and an editable Blender scene with packed texture if Blender is available.
• Base, face-HD and final-HD meshes in the same coordinate frame.
• Textured turntable contact sheet and untextured before/after comparisons.
• Final camera-space normal PNGs and 16-bit depth PNGs for front, both sides, back and top, with camera parameters and depth ranges. Keep generated guides separate from these final measurements of the mesh.
• Reusable scripts, settings, accepted ImageGen instructions, frame list and a short validation report.

Use the actual available tools. If a capability is missing, finish every feasible stage, identify the exact limitation and save the intermediate files and commands needed to resume. Never claim an edit, export or verification that was not performed. Reply in the user's language.
