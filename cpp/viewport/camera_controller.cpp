// Adapted in part from RoboCute rbc/runtime/src/app/camera_controller.cpp,
// commit 61047fb, Copyright RoboCute contributors, Apache-2.0. See NOTICE.
#include "camera_controller.h"

#include <algorithm>
#include <cmath>
#include <utility>

#include <luisa/core/mathematics.h>

namespace dynalink::viewport {

using luisa::float3;

namespace {
constexpr float pitch_limit = 0.48f * 3.14159265f; // RoboCute clamps pitch to +-0.48 pi
constexpr float3 world_up{0.0f, 1.0f, 0.0f};
} // namespace

float3 CameraController::forward() const {
    // RoboCute convention: pitch = asin(dir.y), yaw = atan2(-dir.x, dir.z).
    return float3{-std::sin(_yaw) * std::cos(_pitch), std::sin(_pitch),
                  std::cos(_yaw) * std::cos(_pitch)};
}

CameraController::Pose CameraController::pose() const {
    const auto f = forward();
    const auto r = luisa::normalize(luisa::cross(f, world_up));
    const auto u = luisa::cross(r, f);
    return Pose{_target - f * _distance, f, r, u, std::tan(0.5f * fov_y)};
}

void CameraController::frame_box(float3 lo, float3 hi) {
    _target = 0.5f * (lo + hi);
    const float radius = 0.5f * luisa::length(hi - lo);
    _distance = 1.15f * radius / std::sin(0.5f * fov_y);
    _yaw = -0.65f;
    _pitch = -0.22f;
    _changed = true;
}

void CameraController::mouse_press(MouseButton button, float x, float y) {
    if (_drag == MouseButton::None) _drag = button;
    _mouse = {x, y};
}

void CameraController::mouse_release(MouseButton button) {
    if (_drag == button) _drag = MouseButton::None;
}

void CameraController::mouse_move(float x, float y) {
    const luisa::float2 now{x, y};
    const auto delta = now - _mouse;
    _mouse = now;
    switch (_drag) {
        case MouseButton::Left: _orbit_delta += delta; break;
        case MouseButton::Middle: _pan_delta += delta; break;
        case MouseButton::Right: _look_delta += delta; break;
        default: break;
    }
}

void CameraController::wheel(float steps) { _wheel += steps; }

void CameraController::key(MoveKey key, bool down) { _keys[static_cast<int>(key)] = down; }

void CameraController::release_all() {
    _drag = MouseButton::None;
    std::fill(std::begin(_keys), std::end(_keys), false);
}

bool CameraController::active() const {
    return _drag != MouseButton::None || _wheel != 0.0f;
}

bool CameraController::update(float dt, float width, float height) {
    width = std::max(width, 1.0f);
    height = std::max(height, 1.0f);
    bool changed = std::exchange(_changed, false);
    const auto nonzero = [](luisa::float2 d) { return d.x != 0.0f || d.y != 0.0f; };
    if (const auto delta = std::exchange(_orbit_delta, luisa::float2{0.0f}); nonzero(delta)) {
        // Orbit about the target; dragging moves the scene with the cursor.
        _yaw += delta.x / width * rotation_speed;
        _pitch = std::clamp(_pitch - delta.y / height * rotation_speed, -pitch_limit, pitch_limit);
        changed = true;
    }
    if (const auto delta = std::exchange(_pan_delta, luisa::float2{0.0f}); nonzero(delta)) {
        // The point on the target plane stays under the cursor.
        const auto p = pose();
        const float scale = 2.0f * _distance * p.tan_half_fov_y / height;
        _target += (-delta.x * p.right + delta.y * p.up) * scale;
        changed = true;
    }
    if (const auto delta = std::exchange(_look_delta, luisa::float2{0.0f}); nonzero(delta)) {
        // RoboCute fly look: rotate in place about the eye.
        const auto eye = pose().eye;
        _yaw += delta.x / width * rotation_speed;
        _pitch = std::clamp(_pitch - delta.y / height * rotation_speed, -pitch_limit, pitch_limit);
        _target = eye + forward() * _distance;
        changed = true;
    }

    if (_drag == MouseButton::Right) {
        // RoboCute WASD while the right button is held, scaled to the view.
        const float speed = _distance * (_keys[int(MoveKey::Fast)]   ? move_speed_fast
                                         : _keys[int(MoveKey::Slow)] ? move_speed_slow
                                                                     : move_speed);
        const auto p = pose();
        float3 move{0.0f};
        if (_keys[int(MoveKey::Forward)]) move += p.forward;
        if (_keys[int(MoveKey::Back)]) move -= p.forward;
        if (_keys[int(MoveKey::Right)]) move += p.right;
        if (_keys[int(MoveKey::Left)]) move -= p.right;
        if (_keys[int(MoveKey::Up)]) move += world_up;
        if (_keys[int(MoveKey::Down)]) move -= world_up;
        if (luisa::any(move != 0.0f)) {
            _target += move * speed * dt;
            changed = true;
        }
    }

    if (_wheel != 0.0f) {
        _distance = std::clamp(_distance * std::pow(0.85f, _wheel), 1.0e-3f, 1.0e5f);
        _wheel = 0.0f;
        changed = true;
    }
    return changed;
}

} // namespace dynalink::viewport
