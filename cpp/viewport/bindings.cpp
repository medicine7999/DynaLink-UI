// Python module dynalink_viewport: the D3D12 viewport with the demo renderer.
// Python embeds the returned QWindow with QWidget.createWindowContainer after
// shiboken6.wrapInstance (see dynalink_ui/viewport.py).
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>

// Python before Qt: Qt's keyword macros clash with Python's headers.
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <QPointer>
#include <luisa/luisa-compute.h>

#include "dx_interop.h"
#include "renderer.h"
#include "rhi_window.h"

namespace py = pybind11;

namespace dynalink::viewport {
namespace lc = luisa::compute;
namespace {

// A LuisaCompute dx device created with the viewport's state hooks. An engine
// that already owns a dx device passes make_dx_device_ext() in its own
// DeviceConfig instead.
struct DxSession {
    std::unique_ptr<lc::Context> context;
    lc::Device device;

    explicit DxSession(const std::string &runtime_dir) {
        context = std::make_unique<lc::Context>(runtime_dir);
        lc::DeviceConfig config{};
        config.extension = make_dx_device_ext();
        device = context->create_device("dx", &config);
    }
};

class DemoViewport {
public:
    explicit DemoViewport(const std::string &runtime_dir) {
        auto session = std::make_shared<DxSession>(runtime_dir);
        // The renderer keeps the device alive for as long as the window uses it.
        _renderer = std::shared_ptr<DemoRenderer>(new DemoRenderer(session->device),
                                                  [session](DemoRenderer *r) { delete r; });
        _window = new RhiWindow(_renderer);
    }
    ~DemoViewport() {
        // A window that was never embedded has no owner but us.
        if (_window && _window->parent() == nullptr && !_window->isVisible()) delete _window.data();
    }

    uintptr_t window_address() const { return reinterpret_cast<uintptr_t>(_window.data()); }
    void frame() { _renderer->frame_all(); }

    py::object capture() {
        std::vector<uint8_t> rgba;
        uint32_t width = 0, height = 0;
        if (!_renderer->capture(rgba, width, height)) return py::none();
        py::array_t<uint8_t> out({py::ssize_t(height), py::ssize_t(width), py::ssize_t(4)});
        std::memcpy(out.mutable_data(), rgba.data(), rgba.size());
        return out;
    }

    py::dict stats() const {
        py::dict out;
        out["fps"] = _window ? _window->frames_per_second() : 0.0;
        out["backend"] = _window ? _window->backend_name().toStdString() : std::string{"none"};
        out["frames_rendered"] = _renderer->frames_rendered();
        return out;
    }

private:
    std::shared_ptr<DemoRenderer> _renderer;
    QPointer<RhiWindow> _window;
};

} // namespace
} // namespace dynalink::viewport

PYBIND11_MODULE(dynalink_viewport, m) {
    using dynalink::viewport::DemoViewport;
    m.doc() = "D3D12 viewport: LuisaCompute renders, Qt RHI presents on the same device and queue.";
    py::class_<DemoViewport>(m, "DemoViewport",
                             "Demo scene (sphere and ground grid) in a D3D12 RHI window.")
        .def(py::init<const std::string &>(), py::arg("runtime_dir"),
             "Create a LuisaCompute dx device from the backends in runtime_dir")
        .def("window_address", &DemoViewport::window_address,
             "Address of the QWindow, for shiboken6.wrapInstance")
        .def("frame", &DemoViewport::frame, "Frame the scene")
        .def("capture", &DemoViewport::capture,
             "Copy the presented image to an (H, W, 4) uint8 array, for tests")
        .def("stats", &DemoViewport::stats);
}
