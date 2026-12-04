// Orbit, pan and fly camera for the D3D12 viewport.
//
// The fly mode (right mouse + WASD, Shift fast, Space slow, pitch limit,
// rotation and wheel scales) is adapted from RoboCute
// rbc/runtime/src/app/camera_controller.cpp, commit 61047fb,
// Copyright RoboCute contributors, Apache-2.0. See NOTICE.
// Orbit and the cursor-following pan are written for this viewer.
#pragma once

#include <luisa/core/basic_types.h>

namespace dynalink::viewport {

enum class MouseButton { None, Left, Middle, Right };
enum class MoveKey { Forward, Back, Left, Right, Up, Down, Fast, Slow };

class CameraController {
public:
    struct Pose {
        luisa::float3 eye;
        luisa::float3 forward;
        luisa::float3 right;
        luisa::float3 up;
        float tan_half_fov_y;
    };

    // Look at the box from a three-quarter view that fits it in the frame.
    void frame_box(luisa::float3 lo, luisa::float3 hi);

    void mouse_press(MouseButton button, float x, float y);
    void mouse_release(MouseButton button);
    void mouse_move(float x, float y);
    void wheel(float steps);
    void key(MoveKey key, bool down);
    void release_all();

    // Applies the input gathered since the last call. Returns true when the
    // pose changed.
    bool update(float delta_seconds, float viewport_width, float viewport_height);

    [[nodiscard]] Pose pose() const;
    [[nodiscard]] bool active() const;

    float rotation_speed = 4.0f;    // radians per viewport width (RoboCute)
    float move_speed = 1.0f;        // viewport lengths per second (RoboCute)
    float move_speed_fast = 2.0f;
    float move_speed_slow = 0.3f;
    float fov_y = 0.7854f;

private:
    [[nodiscard]] luisa::float3 forward() const;

    luisa::float3 _target{0.0f};
    float _distance = 3.0f;
    float _yaw = 0.0f;
    float _pitch = 0.0f;

    MouseButton _drag = MouseButton::None;
    luisa::float2 _mouse{0.0f};
    // Motion is binned by drag mode as it arrives, so a drag that starts and
    // ends between two frames still moves the camera.
    luisa::float2 _orbit_delta{0.0f};
    luisa::float2 _pan_delta{0.0f};
    luisa::float2 _look_delta{0.0f};
    float _wheel = 0.0f;
    bool _keys[8]{};
    bool _changed = true;
};

} // namespace dynalink::viewport
