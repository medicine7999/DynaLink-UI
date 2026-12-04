// Boundary between the D3D12 viewport window and a LuisaCompute renderer. The
// window owns the swap chain; the renderer owns the image Qt samples. The shape
// follows RoboCute's IRenderer (rbc/editor/runtime/include/RBCEditorRuntime/infra/
// render/app_base.h, commit 61047fb, Apache-2.0). See NOTICE.
#pragma once

#include <cstdint>
#include <memory>
#include <vector>

#include "camera_controller.h"

namespace luisa::compute {
class Device;
class Stream;
} // namespace luisa::compute

namespace dynalink::viewport {

// Implement this to draw an engine's data into the viewport. Everything is
// recorded on stream(), which shares its D3D12 queue with Qt.
class IRenderer {
public:
    virtual ~IRenderer() = default;
    // The LC device and graphics stream that Qt shares.
    virtual luisa::compute::Device &device() = 0;
    virtual luisa::compute::Stream &stream() = 0;
    // (Re)creates the presented image at this size. Returns its LC handle and
    // its native resource, or zeros when there is nothing to present. Create
    // the image as BYTE4 and register it with share_image_with_raster.
    struct Texture {
        uint64_t handle;
        void *native;
    };
    virtual Texture present_texture(uint32_t width, uint32_t height) = 0;
    // Records LC work for this frame on stream(). Returns true when the image
    // was written.
    virtual bool update(float delta_seconds) = 0;
    virtual CameraController &camera() = 0;
    // F key: frame whatever the renderer shows.
    virtual void frame_all() {}
};

// Reference renderer: a lit sphere above a ground grid, ray-traced with the
// generic LuisaCompute DSL. Copy it as the starting point for an engine's own.
class DemoRenderer final : public IRenderer {
public:
    explicit DemoRenderer(luisa::compute::Device &device);
    ~DemoRenderer() override;

    [[nodiscard]] uint64_t frames_rendered() const;
    // Copies the presented image to `rgba` (width * height * 4 bytes) for tests.
    // Returns false when there is no image yet.
    bool capture(std::vector<uint8_t> &rgba, uint32_t &width, uint32_t &height);

    luisa::compute::Device &device() override;
    luisa::compute::Stream &stream() override;
    Texture present_texture(uint32_t width, uint32_t height) override;
    bool update(float delta_seconds) override;
    CameraController &camera() override;
    void frame_all() override;

private:
    struct Impl;
    std::unique_ptr<Impl> _impl;
};

} // namespace dynalink::viewport
