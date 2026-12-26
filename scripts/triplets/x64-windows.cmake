# vcpkg's x64-windows, built to the same bytes every time (D124): no time stamps in objects, libraries and programs
# (/Brepro), and the commit's time for tools that write a date (OpenSSL's "built on": SOURCE_DATE_EPOCH, passed in).
# Used through VCPKG_OVERLAY_TRIPLETS (scripts/build.py); its contents are in vcpkg's ABI hash, so a cached package
# built without them is not reused.
set(VCPKG_TARGET_ARCHITECTURE x64)
set(VCPKG_CRT_LINKAGE dynamic)
set(VCPKG_LIBRARY_LINKAGE dynamic)
set(VCPKG_PROVIDED_FORTRAN ON)
set(VCPKG_C_FLAGS "/Brepro")
set(VCPKG_CXX_FLAGS "/Brepro")
set(VCPKG_LINKER_FLAGS "/Brepro")
set(VCPKG_ENV_PASSTHROUGH SOURCE_DATE_EPOCH)
# The compiler kept's own parts use (scripts/vsdev.cmd: MSVC 14.44), not the newest Visual Studio's default: CI's runner
# has VS 2026 (14.52), and OpenSSL and zlib came out different bytes there (D223)
set(VCPKG_PLATFORM_TOOLSET v143)
set(VCPKG_PLATFORM_TOOLSET_VERSION 14.44)
# Release builds only: kept links nothing of a debug build, and building both doubled every cold build (the
# Vulkan pieces' compile most of all; D185).
set(VCPKG_BUILD_TYPE release)
