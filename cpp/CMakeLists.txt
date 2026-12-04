cmake_minimum_required(VERSION 3.24)
project(dynalink_viewport LANGUAGES CXX)

# D3D12 viewport: LuisaCompute renders into an image, Qt RHI presents it on the
# same D3D12 device and queue. Windows only.

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

get_filename_component(_DEFAULT_LC_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../LuisaCompute" ABSOLUTE)
set(LUISA_COMPUTE_ROOT "${_DEFAULT_LC_ROOT}" CACHE PATH "LuisaCompute source tree (next branch)")
set(LUISA_COMPUTE_BUILD_DIR "${LUISA_COMPUTE_ROOT}/build-next" CACHE PATH "LuisaCompute build directory")
if (NOT EXISTS "${LUISA_COMPUTE_ROOT}/include/luisa/luisa-compute.h")
    message(FATAL_ERROR "LuisaCompute headers not found at ${LUISA_COMPUTE_ROOT}/include")
endif ()
if (NOT EXISTS "${LUISA_COMPUTE_BUILD_DIR}/lib/luisa-runtime.lib")
    message(FATAL_ERROR "LuisaCompute libraries not found at ${LUISA_COMPUTE_BUILD_DIR}/lib")
endif ()

find_package(Python COMPONENTS Interpreter Development.Module REQUIRED)

# Build against the Qt C++ SDK of the same version as the PySide6 wheel; at run
# time the module uses PySide6's own Qt DLLs. QRhi is only partly compatible
# between Qt minor versions.
set(DYNALINK_QT_DIR "D:/Qt/6.12.1/msvc2022_64" CACHE PATH "Qt C++ SDK matching PySide6")
list(APPEND CMAKE_PREFIX_PATH "${DYNALINK_QT_DIR}")
find_package(Qt6 6.12 REQUIRED COMPONENTS Gui GuiPrivate)
message(STATUS "Qt C++ SDK: ${Qt6_DIR} (${Qt6_VERSION})")

# Prebuilt fullscreen-triangle shaders (see viewport/shaders/README.md), embedded as byte arrays.
set(_QSB_HEADER "${CMAKE_CURRENT_BINARY_DIR}/generated/quad_qsb.h")
set(_QSB_TEXT "#pragma once\n")
foreach (stage vert frag)
    set(_qsb "${CMAKE_CURRENT_SOURCE_DIR}/viewport/shaders/quad.${stage}.qsb")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_qsb}")
    file(READ "${_qsb}" _hex HEX)
    string(REGEX REPLACE "([0-9a-f][0-9a-f])" "0x\\1," _bytes "${_hex}")
    string(APPEND _QSB_TEXT "inline constexpr unsigned char quad_${stage}_qsb[] = {${_bytes}};\n")
endforeach ()
file(GENERATE OUTPUT "${_QSB_HEADER}" CONTENT "${_QSB_TEXT}")

add_library(dynalink_viewport MODULE
    viewport/bindings.cpp
    viewport/camera_controller.cpp
    viewport/demo_renderer.cpp
    viewport/dx_interop.cpp
    viewport/rhi_window.cpp
)

set(NATIVE_OUT_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../dynalink_ui/_native"
    CACHE PATH "Directory for the native module and its runtime")
set_target_properties(dynalink_viewport PROPERTIES
    PREFIX ""
    SUFFIX ".pyd"
    LIBRARY_OUTPUT_DIRECTORY "${NATIVE_OUT_DIR}"
    RUNTIME_OUTPUT_DIRECTORY "${NATIVE_OUT_DIR}"
    ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/lib"
)

target_include_directories(dynalink_viewport PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/viewport"
    "${CMAKE_CURRENT_BINARY_DIR}/generated"
    "${Python_INCLUDE_DIRS}"
    "${LUISA_COMPUTE_ROOT}/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/pybind11/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/BTree/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/spdlog/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/xxHash"
    "${LUISA_COMPUTE_ROOT}/src/ext/magic_enum/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/reproc/reproc/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/reproc/reproc++/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/marl/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/half/include"
    "${LUISA_COMPUTE_ROOT}/src/ext/yyjson/src"
)

# Match the definitions LuisaCompute's own targets export.
target_compile_definitions(dynalink_viewport PRIVATE
    FMT_EXCEPTIONS=0 FMT_HEADER_ONLY=1 FMT_USE_CONSTEVAL=0 FMT_USE_NOEXCEPT=1
    LUISA_ENABLE_DSL=1 LUISA_ENABLE_XIR=1 LUISA_PLATFORM_WINDOWS=1 LUISA_USE_SYSTEM_STL=1
    MARL_DLL=1 MARL_USE_SYSTEM_STL=1 REPROCXX_SHARED REPROC_SHARED
    SPDLOG_DISABLE_DEFAULT_LOGGER SPDLOG_FWRITE_UNLOCKED SPDLOG_NO_EXCEPTIONS SPDLOG_NO_THREAD_ID
    XXH_INLINE_ALL YYJSON_IMPORTS=1 QT_NO_KEYWORDS _DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR _CRT_SECURE_NO_WARNINGS NOMINMAX
)
if (MSVC OR CMAKE_CXX_SIMULATE_ID STREQUAL "MSVC")
    target_compile_options(dynalink_viewport PRIVATE /EHsc /Zc:__cplusplus
        -Wno-invalid-specialization -Wno-deprecated-literal-operator -Wno-elaborated-enum-base)
endif ()

if (Python_LIBRARY_RELEASE)
    set(_PYTHON_LIB "${Python_LIBRARY_RELEASE}")
else ()
    set(_PYTHON_LIB Python::Module)
endif ()
set(_LC_LIB "${LUISA_COMPUTE_BUILD_DIR}/lib")
target_link_libraries(dynalink_viewport PRIVATE
    ${_PYTHON_LIB}
    "${_LC_LIB}/luisa-dsl.lib" "${_LC_LIB}/luisa-runtime.lib" "${_LC_LIB}/luisa-ast.lib"
    "${_LC_LIB}/luisa-xir.lib" "${_LC_LIB}/luisa-core.lib"
    Qt6::Gui Qt6::GuiPrivate
)

# LuisaCompute runtime and backend DLLs beside the module.
file(GLOB _LC_RUNTIME "${LUISA_COMPUTE_BUILD_DIR}/bin/*.dll")
foreach (dll IN LISTS _LC_RUNTIME)
    add_custom_command(TARGET dynalink_viewport POST_BUILD
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${dll}" "$<TARGET_FILE_DIR:dynalink_viewport>")
endforeach ()
