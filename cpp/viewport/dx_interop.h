// D3D12 interop between LuisaCompute and Qt RHI. Only dx_interop.cpp and
// rhi_window.cpp see D3D12 types; a Vulkan port replaces those two files.
#pragma once

#include <cstdint>

#include <luisa/core/stl/memory.h>

namespace luisa::compute {
class Device;
class Stream;
struct DeviceConfigExt;
} // namespace luisa::compute

namespace dynalink::viewport {

// Device extension for the LC DirectX backend. It lets a stream hand an image
// to Qt in the RasterRead state (PIXEL_SHADER_RESOURCE) after every command
// list, and start the next command list from that state.
luisa::unique_ptr<luisa::compute::DeviceConfigExt> make_dx_device_ext();

// Native handles Qt needs to create its QRhi on the LC device and queue.
struct DxHandles {
    void *device;        // ID3D12Device
    void *command_queue; // ID3D12CommandQueue of the stream
    uint32_t adapter_luid_low;
    int32_t adapter_luid_high;
};
DxHandles dx_handles(luisa::compute::Device &device, luisa::compute::Stream &stream);

// Registers `image` (an LC Image handle) on `stream`. Command lists on that
// stream end with the image in RasterRead. Set `written` once a command list
// has done so, so later lists start from RasterRead instead of COMMON.
void share_image_with_raster(uint64_t stream, uint64_t image, bool written);
void stop_sharing(uint64_t stream);

// D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, the layout Qt is told the image
// is in when it wraps it with QRhiTexture::createFrom.
inline constexpr int raster_read_state = 0x80;

} // namespace dynalink::viewport
