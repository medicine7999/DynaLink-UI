// Adapted from RoboCute rbc/editor/runtime/src/ui/RHIWindow.cpp (ensureFullscreenTexture,
// render, window lifecycle) and app_base.cpp (process_qt_handle), commit 61047fb,
// Copyright RoboCute contributors, Apache-2.0. See NOTICE.
#include "rhi_window.h"

#include <QExposeEvent>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPlatformSurfaceEvent>
#include <QWheelEvent>
#include <rhi/qrhi_platform.h>
#include <rhi/qshader.h>

#include "dx_interop.h"
#include "quad_qsb.h"

namespace dynalink::viewport {

namespace {

QShader embedded_shader(const unsigned char *data, size_t size) {
    return QShader::fromSerialized(QByteArray::fromRawData(reinterpret_cast<const char *>(data),
                                                           static_cast<qsizetype>(size)));
}

MouseButton map_button(Qt::MouseButton button) {
    switch (button) {
        case Qt::LeftButton: return MouseButton::Left;
        case Qt::MiddleButton: return MouseButton::Middle;
        case Qt::RightButton: return MouseButton::Right;
        default: return MouseButton::None;
    }
}

bool map_key(int key, MoveKey &out) {
    switch (key) {
        case Qt::Key_W: out = MoveKey::Forward; return true;
        case Qt::Key_S: out = MoveKey::Back; return true;
        case Qt::Key_A: out = MoveKey::Left; return true;
        case Qt::Key_D: out = MoveKey::Right; return true;
        case Qt::Key_E: out = MoveKey::Up; return true;
        case Qt::Key_Q: out = MoveKey::Down; return true;
        case Qt::Key_Shift: out = MoveKey::Fast; return true;
        case Qt::Key_Space: out = MoveKey::Slow; return true;
        default: return false;
    }
}

} // namespace

RhiWindow::RhiWindow(std::shared_ptr<IRenderer> renderer) : _renderer{std::move(renderer)} {
    setSurfaceType(Direct3DSurface);
    _clock.start();
}

RhiWindow::~RhiWindow() {
    if (_rhi) _rhi->finish();
    _pipeline.reset();
    _srb.reset();
    _sampler.reset();
    _texture.reset();
    _rp.reset();
    _ds.reset();
    _sc.reset();
    _rhi.reset();
}

QString RhiWindow::backend_name() const {
    return _rhi ? QString::fromLatin1(_rhi->backendName()) : QStringLiteral("none");
}

void RhiWindow::exposeEvent(QExposeEvent *) {
    if (isExposed() && !_initialized) {
        init();
        resize_swap_chain();
        _initialized = true;
    }
    const QSize surface = _has_swap_chain ? _sc->surfacePixelSize() : QSize();
    if ((!isExposed() || (_has_swap_chain && surface.isEmpty())) && _initialized && !_not_exposed) {
        _not_exposed = true;
    }
    if (isExposed() && _initialized && _not_exposed && !surface.isEmpty()) {
        _not_exposed = false;
        _newly_exposed = true;
    }
    if (isExposed() && !surface.isEmpty()) render();
}

bool RhiWindow::event(QEvent *e) {
    switch (e->type()) {
        case QEvent::UpdateRequest:
            render();
            break;
        case QEvent::PlatformSurface:
            // Release the swap chain while the native window still exists.
            if (static_cast<QPlatformSurfaceEvent *>(e)->surfaceEventType() ==
                QPlatformSurfaceEvent::SurfaceAboutToBeDestroyed) {
                release_swap_chain();
            }
            break;
        default:
            break;
    }
    return QWindow::event(e);
}

void RhiWindow::init() {
    // Qt imports the LC device and the viewport stream's command queue, so
    // LC dispatches and Qt draws are ordered on one queue.
    const auto native = dx_handles(_renderer->device(), _renderer->stream());
    QRhiD3D12InitParams params;
    params.enableDebugLayer = false;
    QRhiD3D12NativeHandles handles;
    handles.dev = native.device;
    handles.minimumFeatureLevel = 0;
    handles.adapterLuidLow = native.adapter_luid_low;
    handles.adapterLuidHigh = native.adapter_luid_high;
    handles.commandQueue = native.command_queue;
    _rhi.reset(QRhi::create(QRhi::D3D12, &params, {}, &handles));
    if (!_rhi) qFatal("Failed to create a D3D12 QRhi on the LuisaCompute device");

    _sc.reset(_rhi->newSwapChain());
    _ds.reset(_rhi->newRenderBuffer(QRhiRenderBuffer::DepthStencil, QSize(), 1,
                                    QRhiRenderBuffer::UsedWithSwapChainOnly));
    _sc->setWindow(this);
    _sc->setDepthStencil(_ds.get());
    _rp.reset(_sc->newCompatibleRenderPassDescriptor());
    _sc->setRenderPassDescriptor(_rp.get());

    _texture.reset(_rhi->newTexture(QRhiTexture::RGBA8, QSize(1, 1)));
    _sampler.reset(_rhi->newSampler(QRhiSampler::Nearest, QRhiSampler::Nearest, QRhiSampler::None,
                                    QRhiSampler::ClampToEdge, QRhiSampler::ClampToEdge));
    _sampler->create();
    _srb.reset(_rhi->newShaderResourceBindings());
    _srb->setBindings({QRhiShaderResourceBinding::sampledTexture(
        0, QRhiShaderResourceBinding::FragmentStage, _texture.get(), _sampler.get())});
    _srb->create();

    _pipeline.reset(_rhi->newGraphicsPipeline());
    _pipeline->setShaderStages(
        {{QRhiShaderStage::Vertex, embedded_shader(quad_vert_qsb, sizeof(quad_vert_qsb))},
         {QRhiShaderStage::Fragment, embedded_shader(quad_frag_qsb, sizeof(quad_frag_qsb))}});
    _pipeline->setVertexInputLayout({});
    _pipeline->setShaderResourceBindings(_srb.get());
    _pipeline->setRenderPassDescriptor(_rp.get());
    _pipeline->create();
}

void RhiWindow::resize_swap_chain() { _has_swap_chain = _sc->createOrResize(); }

void RhiWindow::release_swap_chain() {
    if (_has_swap_chain) {
        _has_swap_chain = false;
        _sc->destroy();
    }
}

void RhiWindow::ensure_texture(const QSize &pixel_size) {
    if (_texture_size == pixel_size) return;
    // Frames in flight may still sample the image that is about to be replaced.
    _rhi->finish();
    const auto texture = _renderer->present_texture(pixel_size.width(), pixel_size.height());
    _texture_size = pixel_size;
    if (texture.native == nullptr) return;
    _texture->setPixelSize(pixel_size);
    _texture->createFrom({reinterpret_cast<quint64>(texture.native), raster_read_state});
    _srb->create();
}

void RhiWindow::render() {
    if (!_has_swap_chain || _not_exposed) return;
    if (_sc->currentPixelSize() != _sc->surfacePixelSize() || _newly_exposed) {
        resize_swap_chain();
        if (!_has_swap_chain) return;
        _newly_exposed = false;
    }
    ensure_texture(_sc->currentPixelSize());
    QRhi::FrameOpResult result = _rhi->beginFrame(_sc.get());
    if (result == QRhi::FrameOpSwapChainOutOfDate) {
        resize_swap_chain();
        if (!_has_swap_chain) return;
        result = _rhi->beginFrame(_sc.get());
    }
    if (result != QRhi::FrameOpSuccess) {
        requestUpdate();
        return;
    }

    const QSize size = _sc->currentPixelSize();
    const qint64 now = _clock.nsecsElapsed();
    const float dt = _last_frame_ns ? float(now - _last_frame_ns) * 1.0e-9f : 0.0f;
    _last_frame_ns = now;
    // LC records and submits its dispatches to the shared queue here, ahead
    // of the command list Qt submits in endFrame.
    _renderer->update(dt);

    QRhiCommandBuffer *cb = _sc->currentFrameCommandBuffer();
    cb->beginPass(_sc->currentFrameRenderTarget(), Qt::black, {1.0f, 0});
    if (_texture_size == size && _texture->nativeTexture().object != 0) {
        cb->setGraphicsPipeline(_pipeline.get());
        cb->setViewport({0, 0, float(size.width()), float(size.height())});
        cb->setShaderResources();
        cb->draw(3);
    }
    cb->endPass();
    _rhi->endFrame(_sc.get());

    ++_fps_frames;
    if (now - _fps_window_start_ns >= 500'000'000) {
        _fps = _fps_frames * 1.0e9 / double(now - _fps_window_start_ns);
        _fps_frames = 0;
        _fps_window_start_ns = now;
    }
    requestUpdate();
}

void RhiWindow::mousePressEvent(QMouseEvent *event) {
    const qreal dpr = devicePixelRatio();
    _renderer->camera().mouse_press(map_button(event->button()), float(event->position().x() * dpr),
                                    float(event->position().y() * dpr));
    requestActivate();
}

void RhiWindow::mouseReleaseEvent(QMouseEvent *event) {
    _renderer->camera().mouse_release(map_button(event->button()));
}

void RhiWindow::mouseMoveEvent(QMouseEvent *event) {
    const qreal dpr = devicePixelRatio();
    _renderer->camera().mouse_move(float(event->position().x() * dpr), float(event->position().y() * dpr));
}

void RhiWindow::wheelEvent(QWheelEvent *event) {
    _renderer->camera().wheel(float(event->angleDelta().y()) / 120.0f);
}

void RhiWindow::keyPressEvent(QKeyEvent *event) {
    MoveKey key;
    if (!event->isAutoRepeat() && map_key(event->key(), key)) _renderer->camera().key(key, true);
    if (event->key() == Qt::Key_F) _renderer->frame_all();
}

void RhiWindow::keyReleaseEvent(QKeyEvent *event) {
    MoveKey key;
    if (!event->isAutoRepeat() && map_key(event->key(), key)) _renderer->camera().key(key, false);
}

void RhiWindow::focusOutEvent(QFocusEvent *) { _renderer->camera().release_all(); }

} // namespace dynalink::viewport
