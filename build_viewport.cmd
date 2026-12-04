@echo off
setlocal
rem Builds dynalink_ui\_native\dynalink_viewport.pyd. Override any of these
rem by setting the variable before calling this script.
if not defined VS_VCVARS set "VS_VCVARS=C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not defined LUISA_COMPUTE_ROOT set "LUISA_COMPUTE_ROOT=%~dp0..\LuisaCompute"
if not defined LUISA_COMPUTE_BUILD_DIR set "LUISA_COMPUTE_BUILD_DIR=%LUISA_COMPUTE_ROOT%\build-next"
rem Qt C++ SDK of the same version as the PySide6 wheel.
if not defined DYNALINK_QT_DIR set "DYNALINK_QT_DIR=D:\Qt\6.12.1\msvc2022_64"
if not defined PY_EXE set "PY_EXE=%~dp0.venv\Scripts\python.exe"

call "%VS_VCVARS%"
if errorlevel 1 exit /b %errorlevel%
cd /d "%~dp0"

set "BUILD_TYPE=Release"
set "MSVC_RT=MultiThreadedDLL"
findstr /C:"CMAKE_BUILD_TYPE:STRING=Debug" "%LUISA_COMPUTE_BUILD_DIR%\CMakeCache.txt" >nul 2>&1
if not errorlevel 1 (
    set "BUILD_TYPE=Debug"
    set "MSVC_RT=MultiThreadedDebugDLL"
)

cmake -S cpp -B cpp\build -G Ninja ^
  -DCMAKE_BUILD_TYPE=%BUILD_TYPE% ^
  -DCMAKE_CXX_COMPILER=clang-cl ^
  -DCMAKE_MSVC_RUNTIME_LIBRARY=%MSVC_RT% ^
  -DLUISA_COMPUTE_ROOT="%LUISA_COMPUTE_ROOT:\=/%" ^
  -DLUISA_COMPUTE_BUILD_DIR="%LUISA_COMPUTE_BUILD_DIR:\=/%" ^
  -DPython_EXECUTABLE="%PY_EXE%" ^
  -DDYNALINK_QT_DIR="%DYNALINK_QT_DIR:\=/%"
if errorlevel 1 exit /b %errorlevel%
cmake --build cpp\build --parallel
exit /b %errorlevel%
