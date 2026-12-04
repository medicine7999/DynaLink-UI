// QWindow that draws an LC image through Qt RHI on the LC D3D12 device.
// Lifecycle and drawing follow RoboCute rbc/editor/runtime/src/ui/RHIWindow.cpp,
// commit 61047fb, Apache-2.0. See NOTICE.
#pragma once

#include <memory>

#include <QElapsedTimer>
#include <QWindow>
#include <rhi/qrhi.h>

#include "renderer.h"

namespace dynalink::viewport {

class RhiWindow final : public QWindow {
public:
    explicit RhiWindow(std::shared_ptr<IRenderer> renderer);
    ~RhiWindow() override;

    [[nodiscard]] double frames_per_second() const { return _fps; }
    [[nodiscard]] QString backend_name() const;

protected:
    void exposeEvent(QExposeEvent *) override;
    bool event(QEvent *) override;
    void mousePressEvent(QMouseEvent *) override;
    void mouseReleaseEvent(QMouseEvent *) override;
    void mouseMoveEvent(QMouseEvent *) override;
    void wheelEvent(QWheelEvent *) override;
    void keyPressEvent(QKeyEvent *) override;
    void keyReleaseEvent(QKeyEvent *) override;
    void focusOutEvent(QFocusEvent *) override;

private:
    void init();
    void resize_swap_chain();
    void release_swap_chain();
    void render();
    void ensure_texture(const QSize &pixel_size);

    std::shared_ptr<IRenderer> _renderer;
    std::unique_ptr<QRhi> _rhi;
    std::unique_ptr<QRhiSwapChain> _sc;
    std::unique_ptr<QRhiRenderBuffer> _ds;
    std::unique_ptr<QRhiRenderPassDescriptor> _rp;
    std::unique_ptr<QRhiTexture> _texture;
    std::unique_ptr<QRhiSampler> _sampler;
    std::unique_ptr<QRhiShaderResourceBindings> _srb;
    std::unique_ptr<QRhiGraphicsPipeline> _pipeline;
    QSize _texture_size;
    bool _initialized = false;
    bool _has_swap_chain = false;
    bool _not_exposed = false;
    bool _newly_exposed = false;

    QElapsedTimer _clock;
    qint64 _last_frame_ns = 0;
    qint64 _fps_window_start_ns = 0;
    int _fps_frames = 0;
    double _fps = 0.0;
};

} // namespace dynalink::viewport
