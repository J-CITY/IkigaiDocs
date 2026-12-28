# Page paths (relative to `docs/handbook/`; use for cross-links)

## Engine Documentation (`engine/`)
- core/: app-lifecycle, ecs, objects-components, scenes, coroutines, tasks, input, openxr
- foundation/: reflection, serialization, math, containers-memory, expressions-variables, spatial, profiling
- resources/: vfs, resource-managers, content-delivery, asset-pipeline, shader-pipeline, asset-validation
- rendering/: architecture, rhi, backend-opengl, backend-vulkan, backend-dx12, backend-metal, pipeline-json, render-graph, materials, culling, lighting-shadows-post, post-processing, environment, environment-surface, gi-raytracing, gi-screen-probes-sdf, virtual-geometry, virtual-geometry-cook-format, virtual-geometry-runtime, virtual-geometry-streaming, upscaling-framegen, vector-graphics-gui, tilemap
- simulation/: physics3d, collision, physics2d, destruction, destruction-concave, animation, animation-graph, ragdoll, particles, vehicle
- gameplay/: ai, scripting, audio, network, editor, screenshots, editor-mcp
- reference/: cli-cmake-env, suspected-defects

## Examples (`examples/`)
- index.md, external-game.md, mini-game/ (source files)

## Course (`course/`)
- c0-math/: vectors-matrices, projections, quaternions, curves
- c1-architecture/: game-loop, ecs-storage, system-scheduling, work-stealing, coroutines, reflection-codegen, allocators, resource-management
- c2-gpu/: gpu-pipeline, frames-in-flight, barriers, descriptors-bindless, spirv-cross-compilation, render-graph
- c3-shading/: pbr, deferred, shadow-mapping, ssao-ssr-ssgi, ibl-split-sum, taa, hdr-post, atmosphere, volumetric-clouds, clustered-lighting, auto-exposure
- c4-rt-gi/: acceleration-structures, rt-effects-denoise, ddgi, screen-probes, sdf-tracing, path-tracing
- c5-virtual-geometry/: frustum-bvh, gpu-culling-indirect, hzb-occlusion, cluster-dag-build, screen-space-error (done), streaming, visibility-buffer, software-raster
- c6-simulation/: integrators, sat-contacts, contact-resolution, joints, xpbd, pbf-fluids, fracture, skinning, animation-graphs, ik-fabrik, deterministic-particles, motion-matching, vehicle
- c7-gameplay/: behavior-trees, input-actions, script-embedding, editor-commands, navigation, xr-frame

Links from an engine page to a lesson: `../../course/c1-architecture/game-loop.md`.
