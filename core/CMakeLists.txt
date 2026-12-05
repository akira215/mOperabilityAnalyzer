cmake_minimum_required(VERSION 3.15)
project(markov LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Cross-platform shared library exposing the plain C ABI in markov.h.
# Output: core/build/Release/markov.dll   (Windows, MSVC multi-config)
#         core/build/libmarkov.dll         (Windows, MinGW single-config)
#         core/build/libmarkov.so          (Linux, single-config)
#         core/build/libmarkov.dylib       (macOS)
add_library(markov SHARED
    src/model.cpp
    src/simulate.cpp
    src/api.cpp
    src/internal.h
    include/markov.h
)

target_include_directories(markov PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)

# Required for the symbol to be exported from the DLL on Windows.
target_compile_definitions(markov PRIVATE MARKOV_BUILD_SHARED)

set_target_properties(markov PROPERTIES
    OUTPUT_NAME markov
    POSITION_INDEPENDENT_CODE ON
)

# MinGW (GCC on Windows) links against its runtime DLLs (libstdc++-6.dll,
# libgcc_s_seh-1.dll, libwinpthread-1.dll) by default. Python 3.8+ no longer
# searches PATH when resolving a DLL's dependencies, so a dynamically linked
# library fails to load via ctypes. Linking the runtime statically keeps the
# library self-contained. No effect on MSVC / Linux / macOS.
if(MINGW)
    target_link_options(markov PRIVATE -static)
endif()

# A tiny console driver so the library can be smoke-tested without Python:
#   ./markov_selftest
add_executable(markov_selftest src/selftest.cpp)
target_link_libraries(markov_selftest PRIVATE markov)
