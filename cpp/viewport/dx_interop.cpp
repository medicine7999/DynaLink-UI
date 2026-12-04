// Ports the resource-state hooks of RoboCute rbc/runtime/src/graphics/
// dx_device_info.cpp (DXDeviceInfo, add_dx_before_state), commit 61047fb,
// Apache-2.0, onto luisa/backends/ext/dx_config_ext.h. See NOTICE.
#include "dx_interop.h"

#include <map>
#include <mutex>
#include <vector>

#include <luisa/runtime/device.h>
#include <luisa/runtime/stream.h>
#include <luisa/backends/ext/dx_config_ext.h>

namespace dynalink::viewport {
namespace lc = luisa::compute;

namespace {

using Usage = lc::DXCustomCmd::EnhancedResourceUsage;
using UsageType = lc::DXCustomCmd::EnhancedResourceUsageType;

class SharedImageStates final : public lc::DirectXDeviceConfigExt {
public:
    SharedImageStates() {
        std::lock_guard lock{registry_mutex()};
        current() = this;
    }
    ~SharedImageStates() noexcept override {
        std::lock_guard lock{registry_mutex()};
        if (current() == this) current() = nullptr;
    }

    static SharedImageStates *&current() {
        static SharedImageStates *instance = nullptr;
        return instance;
    }
    static std::mutex &registry_mutex() {
        static std::mutex mutex;
        return mutex;
    }

    // The backend asks once per command list. Entries for a stream change
    // only on the thread that records that stream, between command lists.
    luisa::span<const Usage> before_states(uint64_t stream) noexcept override {
        std::lock_guard lock{_mutex};
        auto it = _streams.find(stream);
        return it == _streams.end() ? luisa::span<const Usage>{} : luisa::span<const Usage>{it->second.before};
    }
    luisa::span<const Usage> after_states(uint64_t stream) noexcept override {
        std::lock_guard lock{_mutex};
        auto it = _streams.find(stream);
        return it == _streams.end() ? luisa::span<const Usage>{} : luisa::span<const Usage>{it->second.after};
    }

    void share(uint64_t stream, uint64_t image, bool written) {
        std::lock_guard lock{_mutex};
        auto &entry = _streams[stream];
        const lc::Argument::Texture texture{image, 0u};
        entry.after.clear();
        entry.after.emplace_back(texture, UsageType::RasterRead);
        entry.before.clear();
        if (written) entry.before.emplace_back(texture, UsageType::RasterRead);
    }
    void stop(uint64_t stream) {
        std::lock_guard lock{_mutex};
        _streams.erase(stream);
    }

private:
    struct Entry {
        std::vector<Usage> before;
        std::vector<Usage> after;
    };
    std::mutex _mutex;
    std::map<uint64_t, Entry> _streams;
};

} // namespace

luisa::unique_ptr<lc::DeviceConfigExt> make_dx_device_ext() {
    return luisa::make_unique<SharedImageStates>();
}

DxHandles dx_handles(lc::Device &device, lc::Stream &stream) {
    auto *d3d = static_cast<ID3D12Device *>(device.native_handle());
    const LUID luid = d3d->GetAdapterLuid();
    return DxHandles{d3d, stream.native_handle(), static_cast<uint32_t>(luid.LowPart),
                     static_cast<int32_t>(luid.HighPart)};
}

void share_image_with_raster(uint64_t stream, uint64_t image, bool written) {
    std::lock_guard lock{SharedImageStates::registry_mutex()};
    if (auto *states = SharedImageStates::current()) states->share(stream, image, written);
}

void stop_sharing(uint64_t stream) {
    std::lock_guard lock{SharedImageStates::registry_mutex()};
    if (auto *states = SharedImageStates::current()) states->stop(stream);
}

} // namespace dynalink::viewport
