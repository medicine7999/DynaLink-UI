#version 440
// The LC image already holds display-encoded colour.
layout(location = 0) in vec2 v_uv;
layout(location = 0) out vec4 fragColor;
layout(binding = 0) uniform sampler2D tex;

void main()
{
    fragColor = vec4(texture(tex, v_uv).rgb, 1.0);
}
