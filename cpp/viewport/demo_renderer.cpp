// Reference renderer for the D3D12 viewport: a lit sphere above a ground grid.
// Uses only the generic LuisaCompute API; dx_interop.cpp is the only D3D12 part.
#include "renderer.h"

#include <luisa/luisa-compute.h>

#include "dx_interop.h"

namespace dynalink::viewport {
namespace lc = luisa::compute;

namespace {

constexpr float sphere_radius = 1.0f;

} // namespace

struct DemoRenderer::Impl {
    lc::Device &device;
    lc::Stream stream;
    CameraController camera;
    lc::Image<float> image;
    bool image_written = false;
    bool view_dirty = true;
    uint64_t frames = 0;

    lc::Shader2D<lc::Image<float>, lc::float3, lc::float3, lc::float3, lc::float3, lc::float2> render;

    explicit Impl(lc::Device &d) : device{d}, stream{d.create_stream(lc::StreamTag::GRAPHICS)} {
        lc::Kernel2D trace = [](lc::ImageFloat out, lc::Float3 eye, lc::Float3 forward, lc::Float3 right,
                                lc::Float3 up, lc::Float2 tan_fov) {
            const auto p = lc::dispatch_id().xy();
            const auto size = lc::dispatch_size().xy();
            const auto ndc = (lc::make_float2(p) + 0.5f) / lc::make_float2(size) * 2.0f - 1.0f;
            const auto dir = lc::normalize(forward + ndc.x * tan_fov.x * right - ndc.y * tan_fov.y * up);
            const auto light = luisa::normalize(luisa::make_float3(-0.4f, 0.8f, -0.45f));
            const auto centre = lc::make_float3(0.0f, sphere_radius, 0.0f);

            // Sky, then the ground grid at y = 0.
            lc::Float3 color = lc::lerp(lc::make_float3(0.018f, 0.020f, 0.024f),
                                        lc::make_float3(0.060f, 0.066f, 0.076f),
                                        lc::saturate(dir.y * 0.5f + 0.5f));
            $if (dir.y < -1.0e-4f) {
                const auto t = -eye.y / dir.y;
                const auto hit = eye + t * dir;
                const auto cell = lc::abs(lc::fract(hit.xz() * 2.0f) - 0.5f);
                const auto minor = lc::select(0.0f, 1.0f, lc::any(cell > 0.47f));
                const auto major_cell = lc::abs(lc::fract(hit.xz() * 0.2f) - 0.5f);
                const auto major = lc::select(0.0f, 1.0f, lc::any(major_cell > 0.494f));
                // Soft contact shadow under the sphere.
                const auto d = lc::length(hit.xz() - centre.xz());
                const auto shadow = 1.0f - 0.6f * lc::exp(-d * d * 1.5f);
                const auto ground = (lc::make_float3(0.030f, 0.032f, 0.036f) +
                                     (0.025f * minor + 0.05f * major) * lc::make_float3(1.0f)) * shadow;
                color = lc::lerp(color, ground, lc::exp(-t / 30.0f));
            };

            // Sphere.
            const auto oc = eye - centre;
            const auto b = lc::dot(oc, dir);
            const auto c = lc::dot(oc, oc) - sphere_radius * sphere_radius;
            const auto disc = b * b - c;
            $if (disc > 0.0f) {
                const auto t = -b - lc::sqrt(disc);
                $if (t > 0.0f) {
                    const auto n = lc::normalize(oc + t * dir);
                    const auto diffuse = lc::max(lc::dot(n, light), 0.0f);
                    const auto rim = lc::pow(1.0f - lc::max(-lc::dot(n, dir), 0.0f), 3.0f);
                    const auto albedo = lc::make_float3(0.85f, 0.45f, 0.20f);
                    color = albedo * (0.12f + 1.6f * diffuse) + 0.25f * rim * lc::make_float3(0.4f, 0.5f, 0.9f);
                };
            };
            const auto mapped = lc::pow(-lc::expm1(-color * 1.6f), 1.0f / 2.2f);
            out.write(p, lc::make_float4(mapped, 1.0f));
        };
        render = device.compile(trace);
        camera.frame_box(luisa::make_float3(-1.5f, 0.0f, -1.5f), luisa::make_float3(1.5f, 2.0f, 1.5f));
    }

    ~Impl() {
        stream << lc::synchronize();
        stop_sharing(stream.handle());
    }
};

DemoRenderer::DemoRenderer(lc::Device &device) : _impl{std::make_unique<Impl>(device)} {}

DemoRenderer::~DemoRenderer() = default;

uint64_t DemoRenderer::frames_rendered() const { return _impl->frames; }

bool DemoRenderer::capture(std::vector<uint8_t> &rgba, uint32_t &width, uint32_t &height) {
    auto &s = *_impl;
    if (!s.image || !s.image_written) return false;
    width = s.image.size().x;
    height = s.image.size().y;
    rgba.resize(size_t(width) * height * 4u);
    s.stream << s.image.copy_to(rgba.data()) << lc::synchronize();
    return true;
}

lc::Device &DemoRenderer::device() { return _impl->device; }

lc::Stream &DemoRenderer::stream() { return _impl->stream; }

CameraController &DemoRenderer::camera() { return _impl->camera; }

void DemoRenderer::frame_all() {
    _impl->camera.frame_box(luisa::make_float3(-1.5f, 0.0f, -1.5f), luisa::make_float3(1.5f, 2.0f, 1.5f));
}

IRenderer::Texture DemoRenderer::present_texture(uint32_t width, uint32_t height) {
    auto &s = *_impl;
    if (width == 0u || height == 0u) return {};
    if (!s.image || s.image.size().x != width || s.image.size().y != height) {
        // Qt may still sample the old image in a frame in flight; the window
        // waits for the queue to drain before asking for a new size.
        s.stream << lc::synchronize();
        s.image = s.device.create_image<float>(lc::PixelStorage::BYTE4, width, height);
        s.image_written = false;
        share_image_with_raster(s.stream.handle(), s.image.handle(), false);
    }
    return {s.image.handle(), s.image.native_handle()};
}

bool DemoRenderer::update(float delta_seconds) {
    auto &s = *_impl;
    if (!s.image) return false;
    const auto size = s.image.size();
    const bool moved = s.camera.update(delta_seconds, float(size.x), float(size.y));
    if (!(moved || s.view_dirty || !s.image_written)) return false;
    const auto pose = s.camera.pose();
    const float aspect = float(size.x) / float(size.y);
    s.stream << s.render(s.image, pose.eye, pose.forward, pose.right, pose.up,
                         luisa::make_float2(pose.tan_half_fov_y * aspect, pose.tan_half_fov_y))
                    .dispatch(size);
    if (!s.image_written) {
        // From the next command list on, LC starts from the RasterRead state
        // that the previous list (and Qt) left the image in.
        s.image_written = true;
        share_image_with_raster(s.stream.handle(), s.image.handle(), true);
    }
    s.view_dirty = false;
    ++s.frames;
    return true;
}

} // namespace dynalink::viewport
